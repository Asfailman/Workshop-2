import asyncio
import importlib
import os
import re
import sys
from pathlib import Path
from typing import Dict, Any, Optional, List, Tuple

# Ensure the AI module directory and repo root are in sys.path
CURRENT_DIR = Path(__file__).resolve().parent
REPO_ROOT = CURRENT_DIR.parents[2]
AI_DIR = REPO_ROOT / "AI"

for path in [str(AI_DIR), str(REPO_ROOT)]:
    if path not in sys.path:
        sys.path.insert(0, path)

# Import NLPModule
try:
    from AI.nlp_module import NLPModule
except ImportError:
    try:
        NLPModule = getattr(importlib.import_module("nlp_module"), "NLPModule", None)
    except Exception:
        NLPModule = None

# Import CampusNLP preprocessor & entity resolver
try:
    from AI.campus_nlp import CampusNLP
except ImportError:
    try:
        CampusNLP = getattr(importlib.import_module("campus_nlp"), "CampusNLP", None)
    except Exception:
        CampusNLP = None

# Import backend knowledge base and routing
from backend.knowledge_base.repository import KnowledgeBaseRepository
from backend.services.routing_service import RoutingService

# Import recommendation engine
try:
    from AI.recommendation import RecommendationEngine
except ImportError:
    try:
        RecommendationEngine = getattr(importlib.import_module("recommendation"), "RecommendationEngine", None)
    except Exception:
        RecommendationEngine = None


class AssistantService:
    """
    Intelligent Assistant Service integrating Member 2's NLPModule (Ollama LLM)
    with campus map routing, knowledge base lookup, and recommendation engine.
    """

    def __init__(self, default_model: Optional[str] = None):
        # Allow model override via OLLAMA_MODEL environment variable; default to fast llama3.2:1b (falls back to llama3.2:3b)
        self.default_model = default_model or os.environ.get("OLLAMA_MODEL", "llama3.2:1b")
        self._sessions: Dict[str, Any] = {}
        self._session_memory: Dict[str, Dict[str, Any]] = {}
        self.repository = KnowledgeBaseRepository()
        self.routing_service = RoutingService()
        self.recommendation_engine = (
            RecommendationEngine() if RecommendationEngine is not None else None
        )

    def get_or_create_session(self, session_id: str):
        """Retrieve existing NLPModule instance for the session or create a new one."""
        if session_id not in self._sessions:
            if NLPModule is None:
                raise RuntimeError("NLPModule could not be imported from AI/nlp_module.py")
            try:
                self._sessions[session_id] = NLPModule(model=self.default_model)
            except ValueError:
                if self.default_model != "llama3.2:3b" and not os.environ.get("OLLAMA_MODEL"):
                    self._sessions[session_id] = NLPModule(model="llama3.2:3b")
                else:
                    raise
            if session_id not in self._session_memory:
                self._session_memory[session_id] = {
                    "last_destination": None,
                    "last_building": None,
                    "last_category": None,
                    "last_intent": None,
                    "last_topic": None,
                    "awaiting_direction_confirmation": False,
                    "direction_destination": None,
                }
        return self._sessions[session_id]

    def reset_session(self, session_id: str) -> bool:
        """Clear conversation history and context for a specific session."""
        if session_id in self._sessions:
            self._sessions[session_id].reset()
            self._session_memory[session_id] = {
                "last_destination": None,
                "last_building": None,
                "last_category": None,
                "last_intent": None,
                "last_topic": None,
                "awaiting_direction_confirmation": False,
                "direction_destination": None,
            }
            return True
        return False

    def _get_memory(self, session_id: str) -> Dict[str, Any]:
        """Get or initialize memory for session."""
        if session_id not in self._session_memory:
            self._session_memory[session_id] = {
                "last_destination": None,
                "last_building": None,
                "last_category": None,
                "last_intent": None,
                "last_topic": None,
                "awaiting_direction_confirmation": False,
                "direction_destination": None,
            }
        return self._session_memory[session_id]

    @staticmethod
    def _normalize_location_query(text: str) -> str:
        """
        Normalizes colloquial speech, contractions, room abbreviations, and typos
        to canonical names for accurate entity matching.
        """
        s = text.lower().strip()
        # Remove polite filler words and request phrases
        s = re.sub(
            r'\b(can you|could you|please|pls|show me|bring me to|take me to|where is|how to get to|directions to|path to|route to|short path to|walking directions to)\b',
            '',
            s
        ).strip()
        # Contractions & room abbreviations with room numbers
        s = re.sub(r'\bprog(?:ram(?:ming)?)?\s*(?:lab(?:oratory)?)?\s*([1-4])\b', r'programming lab \1', s)
        s = re.sub(r'\bmakmal\s*program(?:ming)?\s*([1-4])\b', r'makmal pengaturcaraan \1', s)
        s = re.sub(r'\bai\s*(?:lab(?:oratory)?)?\s*([1-4])\b', r'ai lab \1', s)
        s = re.sub(r'\b(?:data(?:base)?|db)\s*(?:lab(?:oratory)?)?\s*([1-3])\b', r'database lab \1', s)
        s = re.sub(r'\b(?:soft(?:ware)?\s*eng(?:ineering)?|se)\s*(?:lab(?:oratory)?)?\s*([1-3])\b', r'software engineering lab \1', s)
        s = re.sub(r'\b(?:multi(?:media)?|mm)\s*(?:lab(?:oratory)?)?\s*([1-4])\b', r'multimedia lab \1', s)
        s = re.sub(r'\b(?:net(?:work)?)\s*(?:lab(?:oratory)?)?\s*([1-2])\b', r'network lab \1', s)
        s = re.sub(r'\b(?:lec(?:ture)?\s*room|bilik\s*kuliah|bk)\s*([0-9]{1,2})\b', r'lecture room \1', s)
        s = re.sub(r'\bdewan\s*seminar\b', r'seminar hall', s)
        s = re.sub(r'\b(?:audio\s*recording|rakaman\s*audio)\s*(?:room)?\s*([1-2])\b', r'audio recording room \1', s)
        # Facilities & common locations
        s = re.sub(r'\brobot(?:ic(?:s)?)?\s*lab\b', r'robotics lab', s)
        s = re.sub(r'\bvr\s*lab\b', r'virtual reality lab', s)
        s = re.sub(r'\bgames?\s*lab\b', r'computer games lab', s)
        s = re.sub(r'\bcommon\s*room\b', r'students common room', s)
        s = re.sub(r'\bdiscussion\s*room\b', r'discussion room', s)
        s = re.sub(r'\bbincang\b', r'discussion room', s)
        s = re.sub(r'\bseminar\s*(?:hall|room)?\b', r'seminar hall', s)
        s = re.sub(r'\bexam\s*hall\b', r'seminar hall', s)
        s = re.sub(r'\bviva\s*(?:room)?\b', r'viva room', s)
        s = re.sub(r'\bmeet(?:ing)?\s*room\b', r'main meeting room', s)
        s = re.sub(r'\bcact\b', r'c-act', s)
        s = re.sub(r'\b(?:bilik\s+)?clear(?:\s+room)?\b', r'clear room', s)

        # STT phonetic corrections for common speech-to-text misrecognitions
        s = re.sub(r'\bbilly\s*kulia\s*(?:to|too|two)\b', r'bilik kuliah 2', s)
        s = re.sub(r'\bbilly\s*kulia\s*(?:tree|free|three)\b', r'bilik kuliah 3', s)
        s = re.sub(r'\bbilly\s*kulia\s*(?:tour|for|door|four)\b', r'bilik kuliah 4', s)
        s = re.sub(r'\bbilly\s*kulia\s*(?:that|dat)\s*one\b', r'bilik kuliah 1', s)
        s = re.sub(r'\bbilly\s*kulia\s*([0-9]{1,2})\b', r'bilik kuliah \1', s)
        s = re.sub(r'\bbilly\s*kulia\b', r'bilik kuliah', s)
        s = re.sub(r'\b(?:where\s+did\s+europe|where\s+do\s+you\s+and\s+europe)\b', r'where is dewan kuliah', s)
        s = re.sub(r'\bprogram\s+(?:that|dat)\s*one\b', r'programming lab 1', s)
        s = re.sub(r'\bprog(?:ram(?:ming)?)?\s*lab\s+(?:that|dat)\s*one\b', r'programming lab 1', s)
        s = re.sub(r'\bai\s+lab\s+(?:tour|for|door)\b', r'ai lab 4', s)
        s = re.sub(r'\bai\s+lab\s+(?:to|too)\b', r'ai lab 2', s)
        s = re.sub(r'\bai\s+lab\s+(?:tree|free)\b', r'ai lab 3', s)
        s = re.sub(r'\b(?:mac\s*mall|mak\s*mal|muck\s*mall)\b', r'makmal', s)
        s = re.sub(r'\bmulti(?:media)?\s*(?:lab\s*)?(?:tour|for|door)\b', r'multimedia lab 4', s)
        s = re.sub(r'\bmulti(?:media)?\s*(?:lab\s*)?(?:to|too)\b', r'multimedia lab 2', s)
        s = re.sub(r'\bmulti(?:media)?\s*(?:lab\s*)?(?:tree|free)\b', r'multimedia lab 3', s)
        s = re.sub(r'\bmulti(?:media)?\s*(?:lab\s*)?(?:that|dat)\s*one\b', r'multimedia lab 1', s)
        return s

    def _find_location_in_text(self, text: str) -> Optional[Dict]:
        """
        Intelligently scan text for any known campus location name or alias.
        Uses CampusNLP preprocessor, longest-alias-first resolver, and fuzzy matching.
        """
        if CampusNLP:
            loc = CampusNLP.find_location(text, self.repository)
            if loc:
                return loc

        text_clean = text.strip()
        if not text_clean:
            return None

        # 1. Exact match on name or alias
        exact = self.repository.search_by_name(text_clean)
        if exact:
            return exact

        # 2. Check normalized query
        norm = self._normalize_location_query(text_clean)
        if norm and norm != text_clean.lower():
            exact_norm = self.repository.search_by_name(norm)
            if exact_norm:
                return exact_norm

        # 3. Check alias word boundary matching (longest alias first)
        all_locs = sorted(self.repository.get_all(), key=lambda x: len(x["name"]), reverse=True)
        text_lower = text_clean.lower()
        search_texts = [text_lower]
        if norm and norm != text_lower:
            search_texts.append(norm)

        for st in search_texts:
            for loc in all_locs:
                for alias in loc.get("aliases", []):
                    alias_lower = alias.lower()
                    if re.search(r'\b' + re.escape(alias_lower) + r'\b', st):
                        return loc

        # 4. Check full names and split "/" parts
        for st in search_texts:
            for loc in all_locs:
                loc_name_lower = loc["name"].lower()
                if loc_name_lower in st:
                    return loc
                if "/" in loc["name"]:
                    parts = [p.strip().lower() for p in loc["name"].split("/")]
                    for part in parts:
                        if part in st:
                            return loc

        # 5. Direct Block gateway mapping if user mentions an entire block
        block_match = re.search(r'\bblock\s+([a-e])\b', text_lower)
        if block_match:
            b_letter = block_match.group(1).upper()
            gateways = {
                "A": "MAIN_ENTRANCE",
                "B": "B_B_L1_PROGRAMMING_LAB_1",
                "C": "B_C_L1_SOFTWARE_ENGINEERING_LAB_1",
                "D": "B_D_L1_STUDENTS_COMMON_ROOM",
                "E": "B_E_L1_GAME_ARENA",
            }
            if b_letter in gateways:
                gw = self.repository.get(gateways[b_letter])
                if gw:
                    return gw

        # 6. Fallback repository keyword search
        results = self.repository.search(text_clean)
        if results:
            return results[0]
        if norm and norm != text_clean:
            results_norm = self.repository.search(norm)
            if results_norm:
                return results_norm[0]

        return None

    def _is_affirmative(self, message: str) -> bool:
        """
        Detects whether user's message is an affirmation / confirmation to a previous direction offer.
        Handles casual slang, typos, repeated characters ("yaa", "yeahh", "yesss", "sureee"),
        and short confirmations.
        """
        msg = re.sub(r'[^\w\s]', '', message.lower()).strip()
        words = msg.split()
        if not words:
            return False

        # Never treat a query naming a campus location or facility as a plain yes/no affirmation
        if self._find_location_in_text(message):
            return False
        if re.search(
            r'\b(lab|makmal|room|bilik|hall|dewan|toilet|tandas|restroom|washroom|surau|musolla|stairs?|tangga|bridge|jambatan|bk\s*\d|c-?act|blo(?:ck|k))\b',
            message,
            re.IGNORECASE,
        ):
            return False

        # Never affirmative if it is an interrogative question or modal auxiliary query
        # e.g. 'can you teach me', 'can i learn', 'could you explain', 'what is', 'who are'
        if words[0] in {'can', 'could', 'would', 'should', 'will', 'may', 'might'} and len(words) > 1 and words[1] in {'you', 'i', 'we', 'they', 'he', 'she', 'u'}:
            return False
        if words[0] in {'what', 'who', 'where', 'when', 'why', 'how', 'which'}:
            return False

        # Regex matching common affirmative tokens with elongated or repeated letters
        aff_token_pattern = re.compile(
            r'^(?:'
            r'y+(?:e+s*|a+h*|e+a*h*|e+p*|u+p*)?|'
            r's+u+r+e*|susre|shure|'
            r'o+k+[a-z]*|k+|'
            r'a+l+r+i+g+h+t*|a+l+l+r+i+g+h+t*|a+l+r+i+t+e*|o+r+i+t+e*|'
            r'p+l+(?:e+a*s+e*|s+|z+)|'
            r'b+o+l+e+h*|n+a+k+|'
            r'h+a+a*h*|'
            r'j+o+m+|p+r+o+c+e+e+d+|g+o+|w+a+n+t+s*'
            r')$',
            re.IGNORECASE
        )

        # Multi-word exact affirmations
        exact_phrases = {
            "yes sure", "yes susre", "yes please", "yes pls", "yes ples", "yes please bring me",
            "yes please take me", "sure please", "sure thing", "of course",
            "definitely", "why not", "go ahead", "all right",
            "please do", "yes i would", "yes i want", "yes bring me", "yes guide me",
            "ya tolong", "boleh tolong", "haah nak", "jom pergi", "yes tolong",
            "yes show me", "yes directions", "sure directions", "yes walk", "yes walking",
            "show direction", "show directions", "show me directions", "show me direction",
            "lead the way", "lets go", "let's go", "take me there", "guide me there",
            "bring it on", "yes please guide me", "alright guide me", "ok show me",
            "lets do it", "let's do it", "show the way", "yes take me", "yes please lead",
            "can", "can can", "can lah", "can please", "yes can", "boleh"
        }

        if msg in exact_phrases:
            return True

        if len(words) <= 5:
            if aff_token_pattern.match(words[0]):
                return True
            if any(aff_token_pattern.match(w) for w in words) and any(
                w in {"bring", "take", "guide", "lead", "show", "direct", "directions", "way", "walk", "walking", "path"}
                for w in words
            ):
                return True

        return False

    def _is_negative(self, message: str) -> bool:
        """Detects whether user is explicitly declining or canceling a direction offer."""
        msg_lower = message.lower().strip()
        # If user is providing an origin or correction ("no from X", "no to Y", "no I mean X"), it is NOT a decline!
        if re.search(r'\b(?:from|dari|dr|start\s+from|starting\s+from|to|ke|i\s+mean|actually|instead|bukan|maksud\s+saya)\b', msg_lower):
            return False

        msg = re.sub(r'[^\w\s]', '', msg_lower).strip()
        negatives = {
            "no", "nope", "nah", "no thanks", "no thank you", "dont", "don't",
            "cancel", "stop", "nevermind", "never mind", "takpe", "tak nak",
            "xnak", "tak payah", "tak mau", "not now", "tak perlu", "tak pe"
        }
        if msg in negatives:
            return True

        if re.match(r'^(?:no|tak|xnak|tak nak)\s+(?:thanks?|thank\s+you|need|need\s+directions?|terima\s+kasih|lah|la|je|sahaja|now)?$', msg):
            return True

        return False

    def _is_navigation_command(self, message: str) -> bool:
        """Detects whether user is explicitly commanding navigation / walking guidance."""
        if CampusNLP and CampusNLP.is_navigation_intent(message):
            return True
        msg_lower = message.lower().strip()
        patterns = [
            r'\bbring me\b',
            r'\bcan you bring me\b',
            r'\bcould you bring me\b',
            r'\btake me\b',
            r'\bcan you take me\b',
            r'\bguide me\b',
            r'\blead me\b',
            r'\bdirect me\b',
            r'\bshow me\b',
            r'\bshow me the way\b',
            r'\bshow the way\b',
            r'\bshow direction\b',
            r'\bshow directions\b',
            r'\bshow the direction\b',
            r'\bshow the directions\b',
            r'\bgive (?:me )?(?:the )?(?:directions?|route|way|path)\b',
            r'\bwalking directions\b',
            r'\bdirections? (?:to|for)\b',
            r'^(?:please\s+|pls\s+|can\s+you\s+|could\s+you\s+)?directions?\b',
            r'^(?:please\s+|pls\s+|can\s+you\s+|could\s+you\s+)?(?:guide|navigate)\b',
            r'\bnavigate to\b',
            r'\b(?:i\s+)?(?:want|need|would\s+like)\s+to\s+(?:go|walk|get)\b',
            r'\bhow (?:to|do i|can i) (?:get|go|walk)\b',
            r'\bwalk to\b',
            r'\broute to\b',
            r'\bnearest path\b',
            r'\bshortest path\b',
            r'\bshort path\b',
            r'\bshort part\b',
            r'\bclosest path\b',
            r'\bfastest (?:path|route|way)\b',
            r'\bquickest (?:path|route|way)\b',
            r'\bshow (?:me )?(?:short |shortest |nearest )?(?:path|route)\b',
            r'\bjalan ke\b',
            r'\bnak ke\b',
            r'\bbawa saya\b',
            r'\btunjukkan jalan\b',
            r'\btolong pandu\b',
        ]
        if any(re.search(p, msg_lower) for p in patterns):
            return True

        # Treat "show <room/facility>" (e.g., "show network lab 1", "please show bk 1") as a navigation command
        # unless it is an inquiry/overview ("show blocks", "show what is on level 2", "show where is X").
        if (
            re.search(r'\bshow\b', msg_lower)
            and not re.search(r'\b(?:where|what|which|who|when|why|blocks|surround|around|about|info|facilities|kat\s+mana|di\s+mana)\b', msg_lower)
            and self._find_location_in_text(message) is not None
        ):
            return True

        return False

    def _extract_origin_and_destination_candidates(
        self, message: str
    ) -> Tuple[Optional[str], Optional[str]]:
        """
        Extracts raw (origin, destination) strings from user phrasing including Manglish:
        e.g. 'what good jalan to follow when I from vr lab to kernal', 'jalan dari A ke B'
        """
        msg_clean = message.strip().rstrip("?.!,")
        # Apply STT phonetic & colloquial normalization to allow robust candidate extraction
        msg_clean = self._normalize_location_query(msg_clean)

        patterns = [
            # 1. "<dest> after [my class/class/event at] <orig>"
            # e.g. "I want to go to program lab 3 after my class at ai lab 4", "walk to BK 1 after class at AI lab 2"
            r'(?:.*?\b)?(?:to|ke|towards|head\s+to|walk\s+to|go\s+to|visit)\s+(.+?)\s+(?:after|lepas|selepas)\s+(?:(?:my\s+)?(?:class|lab|lecture|event)\s+(?:at|in|kat|dekat)\s+)?(.+)',
            # 2. "after [my class/class/event at] <orig> ... <dest>"
            # e.g. "after my class at ai lab 4, I want to go to program lab 3"
            r'(?:.*?\b)?(?:after|lepas|selepas)\s+(?:(?:my\s+)?(?:class|lab|lecture|event)\s+(?:at|in|kat|dekat)\s+)?(.+?)(?:,|\s+then|\s+and|\s+so)?\s+(?:i\s+want\s+to\s+go\s+to|i\s+need\s+to\s+go\s+to|how\s+to\s+go\s+to|how\s+do\s+i\s+get\s+to|how\s+can\s+i\s+get\s+to|take\s+me\s+to|bring\s+me\s+to|guide\s+me\s+to|go\s+to|head\s+to|walk\s+to|nak\s+pergi\s+ke|nak\s+ke|to|ke)\s+(.+)',
            # 3. "I am at / in / currently at / starting from <orig> ... <dest>"
            # e.g. "right now I'm in a program that one I want to go to AI lab tour", "I am at ai lab 4, how to go to program lab 3"
            r'(?:.*?\b)?(?:right\s+now\s+)?(?:i\s+am\s+(?:at|in)|i\'m\s+(?:at|in)|im\s+(?:at|in)|currently\s+(?:at|in)|saya\s+di|saya\s+kat|start\s+(?:at|from)|starting\s+(?:at|from))\s+(?:a\s+)?(.+?)(?:,|\s+then|\s+and|\s+so)?\s+(?:how\s+(?:to|do\s+i|can\s+i)\s+(?:get|go|walk)\s+to|take\s+me\s+to|bring\s+me\s+to|guide\s+me\s+to|i\s+want\s+to\s+go\s+to|i\s+need\s+to\s+go\s+to|go\s+to|walk\s+to|head\s+to|nak\s+pergi\s+ke|nak\s+ke|to|ke)\s+(.+)',
            # 3b. "<dest> ... but/and right now I'm at <orig>"
            # e.g. "can I know I want to go meet room but Right now I'm at ai lab 4"
            r'(?:.*?\b)?(?:i\s+want\s+to\s+go(?:\s+to)?|i\s+need\s+to\s+go(?:\s+to)?|want\s+to\s+go(?:\s+to)?|take\s+me\s+to|bring\s+me\s+to|guide\s+me\s+to|how\s+to\s+(?:get|go)\s+to|go(?:\s+to)?|walk\s+to|head\s+to|nak\s+(?:pergi\s+)?ke)\s+(.+?)\s+(?:,|\bbut\b|\band\b|\bwhile\b|\btapi\b)\s*(?:right\s+now\s+)?(?:i\s+am\s+(?:at|in)|i\'m\s+(?:at|in)|im\s+(?:at|in)|currently\s+(?:at|in)|saya\s+di|saya\s+kat|starting\s+(?:at|from))\s+(?:a\s+)?(.+)',
            # 4. "from <origin> to <dest>" / "dari <origin> ke <dest>" (prefix-resilient)
            r'(?:.*?\b)?(?:from|dari|dr)\s+(.+?)\s+(?:to|ke|towards|sampai)\s+(.+)',
            # 5. "between <origin> and <dest>" / "antara <origin> dan <dest>"
            r'(?:.*?\b)?(?:between|antara)\s+(.+?)\s+(?:and|dan|with|dengan)\s+(.+)',
            # 6. "<dest> from <origin>"
            r'(?:.*?\b)?(?:to|ke|towards)\s+(.+?)\s+(?:from|dari|dr)\s+(.+)',
            # 7. Direct "<origin> to <dest>" without "from" prefix
            r'^(?:can\s+you\s+)?(?:show\s+(?:me\s+)?)?(?:short\s+|shortest\s+|nearest\s+)?(?:path\s+|route\s+|jalan\s+)?(?:from\s+)?(.+?)\s+(?:to|ke|towards)\s+(.+)$',
        ]

        for idx, pattern in enumerate(patterns):
            match = re.search(pattern, msg_clean, re.IGNORECASE)
            if match:
                g1, g2 = match.group(1).strip(), match.group(2).strip()

                # If pattern 7 (now idx 7, without explicit 'from' prefix), ensure g1 is not a navigation command or filler
                if idx == 7:
                    nav_command_pattern = r'\b(take\s+me|bring\s+me|guide\s+me|lead\s+me|direct\s+me|bawa\s+saya|bawa|hantar\s+saya|pandu\s+saya|go|pergi|nak\s+pergi|walk|jalan|ouhh|ohh|i\s+see)\b'
                    if re.search(nav_command_pattern, g1, re.I):
                        continue

                # Patterns with destination first: Pattern 1 (idx 0), Pattern 3b (idx 3), and Pattern 6 (idx 6)
                if idx in (0, 3, 6):
                    dest_cand, orig_cand = g1, g2
                else:
                    orig_cand, dest_cand = g1, g2

                # If query contains sequential multi-stop clauses ("but first", "before that"), let sequential handler process it
                if any(w in dest_cand.lower() for w in ["but first", "before that", "before this", "first then"]):
                    continue

                # Clean polite, navigational, or Manglish filler words
                clean_re = r'\b(please|pls|can you|can i|could you|show me|tell me|give me|take me|bring me|guide me|lead me|bawa saya|short|shortest|nearest|fastest|quickest|path|route|way|jalan|laluan|walk|how to get|how do i get|good|best|what|when i|bila saya|nak|nak pegi|nak pergi|instead|ouhh|ohh|i see|right now|but|i want to|want to|go to|go)\b'
                orig_clean = re.sub(clean_re, '', orig_cand, flags=re.I).strip()
                dest_clean = re.sub(clean_re, '', dest_cand, flags=re.I).strip()

                # If orig_clean is empty after stripping filler commands, then no real origin was provided
                if not orig_clean:
                    continue

                # For Pattern 7 (no explicit 'from', now idx 7), candidate origin MUST be a recognized campus location
                if idx == 7 and not self._find_location_in_text(orig_clean):
                    continue

                final_orig = orig_clean
                final_dest = dest_clean if dest_clean else dest_cand

                if final_orig and final_dest:
                    return final_orig, final_dest

        return None, None

    def _extract_origin_and_destination(
        self, message: str
    ) -> Tuple[Optional[Dict[str, Any]], Optional[Dict[str, Any]], Optional[str], Optional[str]]:
        """
        Extracts both origin and destination objects and candidate strings.
        Returns: (orig_loc, dest_loc, orig_cand_str, dest_cand_str)
        """
        orig_cand, dest_cand = self._extract_origin_and_destination_candidates(message)
        if not orig_cand or not dest_cand:
            return None, None, None, None

        orig_loc = self._find_location_in_text(orig_cand)
        dest_loc = self._find_location_in_text(dest_cand)

        return orig_loc, dest_loc, orig_cand, dest_cand

    def _find_nearest_facility(
        self, current_loc: str, category_or_kw: str = "toilet"
    ) -> Tuple[Optional[Dict[str, Any]], int, Optional[Dict[str, Any]]]:
        """
        Dynamically calculates the shortest path from current_loc to all matching
        facilities (e.g. toilets) and returns the closest one.
        """
        exact_cat = [
            loc for loc in self.repository.get_all()
            if loc.get("category") == category_or_kw
        ]
        candidates = exact_cat or [
            loc for loc in self.repository.get_all()
            if any(category_or_kw in k.lower() for k in loc.get("keywords", []))
            or any(category_or_kw in a.lower() for a in loc.get("aliases", []))
        ]
        if not candidates:
            return None, 0, None

        best_loc = None
        best_dist = float("inf")
        best_route = None

        for loc in candidates:
            loc_id = loc["id"]
            if current_loc == loc_id:
                return loc, 0, {"status": "success", "total_distance": 0, "instructions": ["You are right outside the facility."]}

            route = self.routing_service.get_shortest_route(current_loc, loc_id)
            if "status" in route and route["status"] == "success":
                dist = route.get("total_distance", float("inf"))
                if dist < best_dist:
                    best_dist = dist
                    best_loc = loc
                    best_route = route

        if best_loc:
            return best_loc, best_dist, best_route

        return candidates[0], 0, None

    @staticmethod
    def _append_stair_priority_note(message: str, extra_tip: Optional[str] = None) -> Optional[str]:
        """Adds a brief stair-priority note when a direction request explicitly mentions a lift/elevator."""
        if not re.search(r'\b(lift|elevator|escalator|eskalator)\b', message, re.IGNORECASE):
            return extra_tip
        note = "Note: Directions prioritize using the stairs rather than a lift."
        return f"{extra_tip}\n\n{note}" if extra_tip else note

    def _build_walking_directions_response(
        self, current_loc: str, dest_loc: Dict[str, Any], extra_tip: Optional[str] = None
    ) -> Dict[str, Any]:
        """
        Builds walking directions response.
        If user is already at the destination, returns a human-friendly arrival note instead
        of failing with 'cannot route to same place'.
        """
        dest_id = dest_loc["id"]
        dest_name = dest_loc["name"]
        bld = dest_loc.get("building", "FAIX")
        flr = dest_loc.get("floor", 1)

        # 1. User is ALREADY at the destination
        if current_loc == dest_id:
            if dest_id == "MAIN_ENTRANCE" or "food" in (dest_loc.get("purposes") or []):
                reply = (
                    f"📍 **You're already at the Main Entrance / Lobby (Block A, Level 1)!**\n\n"
                    f"The food stalls selling **Nasi Lemak**, **Karipap & Pau**, **Local Kuih**, snacks, "
                    f"and cold drinks are right here in the lobby area near the entrance. Enjoy your meal! 🥪🥤"
                )
            else:
                reply = (
                    f"📍 **You're already at {dest_name} ({bld}, Level {flr})!**\n\n"
                    f"No walking needed—you've arrived at your destination. "
                    f"Just let me know if I can help you find anywhere else!"
                )

            return {
                "reply": reply,
                "intent": "GUIDANCE_REQUEST",
                "destination_id": dest_id,
                "confidence": 1.0,
                "entities": {
                    "destination": dest_name,
                    "category": dest_loc.get("category"),
                    "building": bld,
                },
                "handoff": {
                    "type": "ARRIVED",
                    "start_id": current_loc,
                    "destination_id": dest_id,
                    "destination_name": dest_name,
                    "message": "You are already at your destination.",
                },
                "route_info": None,
                "recommendations": None,
                "error": None,
            }

        # 2. Compute Dijkstra shortest route
        route_calc = self.routing_service.get_shortest_route(current_loc, dest_id)
        if "status" in route_calc and route_calc["status"] == "success":
            dist = route_calc.get("total_distance", 0)
            start_name = route_calc.get("start", current_loc)
            steps_formatted = "\n".join(
                f"{i+1}. {step}" for i, step in enumerate(route_calc.get("instructions", []))
            )
            tip_text = f"\n\n{extra_tip}" if extra_tip else ""
            disp_dest = CampusNLP.get_preferred_name(dest_name, prefer_english=True) if CampusNLP else dest_name
            disp_start = CampusNLP.get_preferred_name(start_name, prefer_english=True) if CampusNLP else start_name
            reply = (
                f"🚶‍♂️ **Here are your walking directions to {disp_dest} ({bld}, Level {flr}) from {disp_start} ({dist}m):**\n\n"
                f"{steps_formatted}"
                f"{tip_text}\n\n"
                f"Feel free to ask if you need directions to anywhere else!"
            )
            handoff = {
                "type": "NAVIGATION",
                "start_id": current_loc,
                "destination_id": dest_id,
                "destination_name": dest_name,
                "route": route_calc,
            }
            route_info = route_calc
        else:
            reply = (
                f"📍 **{dest_name}** is located in **{bld}, Level {flr}**.\n"
                f"(Walking path currently unavailable from {current_loc})."
            )
            handoff = {
                "type": "NAVIGATION_UNAVAILABLE",
                "start_id": current_loc,
                "destination_id": dest_id,
                "error": route_calc.get("error", "Route could not be calculated"),
            }
            route_info = None

        return {
            "reply": reply,
            "intent": "GUIDANCE_REQUEST",
            "destination_id": dest_id,
            "confidence": 1.0,
            "entities": {
                "destination": dest_name,
                "category": dest_loc.get("category"),
                "building": bld,
            },
            "handoff": handoff,
            "route_info": route_info,
            "recommendations": None,
            "error": None,
        }

    def _record_nlp_turn(
        self, session_id: str, user_msg: str, bot_reply: str, entities: Optional[Dict] = None
    ):
        """Record turn in NLP module session so Ollama LLM conversation context remains synchronized."""
        try:
            if session_id in self._sessions:
                nlp = self._sessions[session_id]
                if hasattr(nlp, "record_turn"):
                    nlp.record_turn(user_msg, bot_reply, entities)
        except Exception:
            pass

    def _handle_block_query(
        self, message: str, session_mem: Dict[str, Any], current_loc: str
    ) -> Optional[str]:
        """
        Handles block-specific queries like "which block", "what blocks are there",
        or "what is in Block B".
        """
        msg_lower = message.lower().strip()

        # 1. Check if user is asking about a specific block (e.g. "what is in Block B" or "Block C")
        #    Skip if the user is specifically asking about a toilet, stair, surau, or bridge in that block.
        is_facility_specific = bool(re.search(
            r'\b(toilet|toilets|restroom|washroom|tandas|bilik air|wc|surau|musolla|prayer room|stair|stairs|staircase|tangga|bridge|skybridge|jambatan|jejantas)\b',
            msg_lower
        ))
        block_match = None if is_facility_specific else re.search(r'\bblo(?:ck|k)\s+([a-e])\b', msg_lower, re.IGNORECASE)
        if block_match:
            block_letter = block_match.group(1).upper()
            block_name = f"Block {block_letter}"
            locs = self.repository.filter_by_building(block_name)
            if locs:
                by_floor: Dict[int, List[str]] = {}
                for l in locs:
                    fl = l.get("floor", 1)
                    by_floor.setdefault(fl, []).append(l["name"])

                lines = [f"🏛️ **Facilities in {block_name}:**\n"]
                for fl in sorted(by_floor.keys()):
                    places = " • ".join(by_floor[fl])
                    lines.append(f"**Level {fl}:**\n{places}\n")

                lines.append("Feel free to ask for directions or details about any of these rooms!")
                return "\n".join(lines)

        # 2. Check if user is asking general "which block" / "what block"
        is_block_inquiry = any(phrase in msg_lower for phrase in [
            "which block", "what block", "what blocks", "list blocks", "show blocks",
            "tell me about the blocks", "which building", "what building", "blocks in ftmk",
            "ada blok apa", "blok mana", "senarai blok"
        ]) or msg_lower in (
            "which block?", "which block", "what block?", "what block",
            "blok mana?", "blok mana", "block?", "building?"
        )

        if is_block_inquiry:
            last_dest = session_mem.get("last_destination")
            if last_dest:
                dest_name = last_dest["name"]
                bld = last_dest.get("building", "FTMK")
                flr = last_dest.get("floor", 1)
                session_mem["direction_destination"] = last_dest
                session_mem["awaiting_direction_confirmation"] = True
                return (
                    f"📍 **{dest_name}** is located in **{bld}, Level {flr}**.\n\n"
                    f"Would you like walking directions from {current_loc}?"
                )
            else:
                return (
                    "🏛️ **FTMK Campus consists of 5 main connected blocks:**\n\n"
                    "• **Block A**: Main Entrance / Lobby (L1), C-ACT, Discussion Rooms (L2-L3), Seminar Hall & Main Meeting Room (L4)\n"
                    "• **Block B**: Lecture Rooms 6 & 7, Bilik VIVA, Programming Labs 1 & 2 (L1), AI Labs 1-4 (L2), Robotics Lab & BITI Workshop (L3), Lecture Rooms 15 & 16 (L3-L4)\n"
                    "• **Block C**: Software Engineering Labs 1-3, Lecture Rooms 1-5 (L1), Database Labs 1-3 (L2), Systems & Network Labs (L3), Programming Labs 3 & 4 (L4)\n"
                    "• **Block D**: Metaverse Studio, Students' Common Room (L1), Computer Games & Multimedia Labs (L2-L3), Mini Theatre & VR Lab (L3), Audio Recording Studios (L3)\n"
                    "• **Block E**: Game Arena (L1), Cybersecurity Competence Center, CCNA & Fiber Optic Labs (L2), Wireless & Cloud Computing Labs (L3)\n\n"
                    "Which block or facility would you like to visit?"
                )

        return None

    def _handle_special_facilities(
        self, message: str, session_mem: Dict[str, Any], current_loc: str
    ) -> Optional[str]:
        """
        Deterministic handling for special queries:
        1. Library queries (FTMK has no internal library)
        2. Food / Cafe queries (food vendors at Lobby / Main Entrance)
        3. Opening hours multi-turn context
        """
        msg_lower = message.lower().strip()

        # -------------------------------------------------------------
        # 1. Opening hours multi-turn check ("when it open", "opening hours", etc.)
        # -------------------------------------------------------------
        is_hours_query = any(phrase in msg_lower for phrase in [
            "when it open", "when does it open", "when is it open", "what time does it open",
            "what time it open", "what time is it open", "opening hours", "opening hour",
            "open hours", "operating hours", "when open", "bila buka", "waktu operasi",
            "pukul berapa buka", "waktu buka"
        ])

        if is_hours_query:
            # Check if user previously discussed the library
            if session_mem.get("last_topic") == "library" or any(w in msg_lower for w in ["lib", "library", "perpustakaan"]):
                c_act_loc = self.repository.get("C-ACT") or self.repository.search_by_name("C-ACT")
                session_mem["direction_destination"] = c_act_loc
                session_mem["awaiting_direction_confirmation"] = True
                return (
                    "🕒 Perpustakaan Laman Hikmah (Main UTeM Library) Opening Hours\n\n"
                    "• Monday – Friday: 8:30 AM – 10:00 PM\n"
                    "• Saturday – Sunday: 9:00 AM – 5:00 PM (open during revision & exam weeks)\n\n"
                    "Note: The main library is located at the central UTeM campus outside FAIX.\n\n"
                    "For study areas inside FAIX, C-ACT (Block A, Level 1) and Discussion Rooms are accessible during regular campus hours (8:00 AM – 6:00 PM).\n\n"
                    "Would you like walking directions to C-ACT?"
                )

            # Check if user previously discussed food
            if session_mem.get("last_topic") == "food":
                main_ent = self.repository.get("MAIN_ENTRANCE")
                session_mem["last_destination"] = main_ent
                session_mem["direction_destination"] = main_ent
                session_mem["awaiting_direction_confirmation"] = True
                return (
                    "🕒 Lobby Food Vendors Operating Hours\n\n"
                    "• Weekdays (Monday – Friday): 7:30 AM – 2:00 PM\n"
                    "• Weekends: Closed\n\n"
                    "You can grab Nasi Lemak, Karipap, Pau, and drinks at the Main Entrance (Block A, Level 1).\n\n"
                    "Would you like walking directions to the Main Entrance?"
                )

            # Check if active destination in session memory
            last_dest = session_mem.get("last_destination")
            if last_dest:
                dest_name = last_dest["name"]
                bld = last_dest.get("building", "FAIX")
                flr = last_dest.get("floor", 1)
                hours = last_dest.get("opening_hours")
                session_mem["direction_destination"] = last_dest
                session_mem["awaiting_direction_confirmation"] = True
                if hours and isinstance(hours, dict):
                    wk = hours.get("weekday", "08:00-18:00")
                    we = hours.get("weekend", "closed")
                    return (
                        f"🕒 Opening Hours for {dest_name} ({bld}, Level {flr})\n\n"
                        f"• Weekdays: {wk}\n"
                        f"• Weekends: {we}\n\n"
                        f"Would you like walking directions from {current_loc}?"
                    )
                else:
                    return (
                        f"🕒 {dest_name} ({bld}, Level {flr}) follows standard FAIX academic hours:\n\n"
                        f"• Weekdays (Monday – Friday): 8:00 AM – 6:00 PM\n"
                        f"• Weekends: Closed\n\n"
                        f"Would you like walking directions from {current_loc}?"
                    )

        # -------------------------------------------------------------
        # 2. Library queries ("where lib", "library", "perpustakaan")
        # -------------------------------------------------------------
        # Ignore programming/software library questions like "python library", "what is a library"
        is_tech_library = bool(re.search(
            r'\b(python|java|js|javascript|react|c\+\+|cpp|standard|software|code|coding|api|npm|pip|import)\s+librar(?:y|ies)\b|'
            r'\bwhat\s+is\s+(?:a\s+)?(?:python|java|js|software|code)?\s*librar(?:y|ies)\b',
            msg_lower
        ))
        is_library_query = (not is_tech_library) and bool(re.search(r'\b(lib|library|perpustakaan|reading room)\b', msg_lower)) and (
            len(msg_lower.split()) <= 3
            or bool(re.search(r'\b(where|find|go|walk|direction|nearest|ftmk|faix|utem|campus|open|hours|kat mana|di mana|cari|ada)\b', msg_lower))
        )
        if is_library_query:
            session_mem["last_topic"] = "library"
            c_act_loc = self.repository.get("C-ACT") or self.repository.search_by_name("C-ACT")
            session_mem["last_destination"] = c_act_loc
            session_mem["direction_destination"] = c_act_loc
            session_mem["awaiting_direction_confirmation"] = True
            return (
                "ℹ️ FAIX does not have a library inside the building.\n\n"
                "• The main university library (Perpustakaan Laman Hikmah) is located at the central UTeM campus.\n"
                "• If you need a study area inside FAIX, you can visit:\n"
                "  • C-ACT (Block A, Level 1)\n"
                "  • Bilik Bincang / Discussion Room (Block A, Level 2)\n"
                "  • Bilik Umum Pelajar / Students' Common Room (Block D, Level 1)\n\n"
                "Would you like walking directions to C-ACT or opening hours for the main library?"
            )

        # -------------------------------------------------------------
        # 3. Food / Cafe / Snack queries ("karipap", "nasi lemak", "pau", "cafe", etc.)
        # -------------------------------------------------------------
        has_specific_campus_food = bool(re.search(
            r'\b(cafe|cafeteria|canteen|nasi lemak|karipap|pau|makan|hungry|lapar|breakfast|sarapan|kuih)\b',
            msg_lower
        ))
        has_generic_food_with_place_intent = bool(re.search(r'\b(food|snacks|snack|drinks|eat|meal|hungry|breakfast|lunch)\b', msg_lower)) and (
            len(msg_lower.split()) <= 3
            or bool(re.search(r'\b(where|buy|find|get|sell|sold|ftmk|faix|campus|lobby|nearest|kat mana|di mana|beli|ada|cari|place|spot|best|good|recommend|near)\b', msg_lower))
        )
        is_food_query = has_specific_campus_food or has_generic_food_with_place_intent
        if is_food_query:
            session_mem["last_topic"] = "food"
            main_ent = self.repository.get("MAIN_ENTRANCE")
            if main_ent:
                session_mem["last_destination"] = main_ent
                session_mem["direction_destination"] = main_ent
                session_mem["last_building"] = main_ent.get("building")

            # If user is specifically commanding navigation ("bring me to food", "directions to food area"),
            # do NOT return the introductory overview text; let handle_query route directly!
            if self._is_navigation_command(msg_lower):
                return None

            session_mem["awaiting_direction_confirmation"] = True

            if current_loc == "MAIN_ENTRANCE":
                return (
                    "🍴 Food & Snacks at FAIX\n\n"
                    "While FAIX does not have a dedicated cafeteria inside the building, local food vendors are located right here at the Main Entrance / Lobby (Block A, Level 1).\n\n"
                    "They sell breakfast and snacks, including:\n"
                    "• Nasi Lemak\n"
                    "• Karipap & Pau\n"
                    "• Local Kuih, Snacks & Cold Drinks\n\n"
                    "Operating hours are typically 7:30 AM – 2:00 PM on weekdays.\n"
                    "Since you are already at the Main Entrance, the vendor tables are right in the lobby near the entrance! 🥪🥤"
                )

            return (
                "🍴 Food & Snacks at FAIX\n\n"
                "While FAIX does not have a dedicated cafeteria inside the building, local food vendors at the Main Entrance / Lobby (Block A, Level 1) sell breakfast and snacks, including:\n"
                "• Nasi Lemak\n"
                "• Karipap & Pau\n"
                "• Local Kuih, Snacks & Cold Drinks\n\n"
                "Operating hours are typically 7:30 AM – 2:00 PM on weekdays.\n\n"
                "Would you like walking directions to the Main Entrance?"
            )

        # -------------------------------------------------------------
        # 4. Toilet / Restroom / Tandas queries (consistent across Levels 1-4)
        # -------------------------------------------------------------
        is_toilet_query = re.search(
            r'\b(toilet|toilets|restroom|restrooms|washroom|washrooms|tandas|bilik air|jamban|lavatory|wc)\b',
            msg_lower
        ) and not re.search(
            r'\b(bridge|bridges|skybridge|skybridges|jambatan|jejantas)\b',
            msg_lower
        )
        if is_toilet_query:
            session_mem["last_topic"] = "toilet"
            has_explicit_target = bool(re.search(
                r'\b(blo(?:ck|k)\s+[a-e]\s*2?|level\s*[1-4]|aras\s*[1-4]|near|nearest|closest|terdekat|beside|by|around|in|at|from|kat|di|dari)\b',
                msg_lower
            ))
            explicit_toilet = None
            origin_override: Optional[Dict[str, Any]] = None
            if has_explicit_target:
                candidate = self._find_location_in_text(message)
                if candidate and candidate.get("category") == "toilet":
                    explicit_toilet = candidate
                elif candidate and candidate.get("id"):
                    origin_override = candidate
                    explicit_toilet, _, _ = self._find_nearest_facility(candidate["id"], "toilet")

            effective_origin_id = origin_override["id"] if origin_override else current_loc
            effective_origin_name = (
                (CampusNLP.get_preferred_name(origin_override["name"], prefer_english=True) if CampusNLP else origin_override["name"])
                if origin_override
                else "Main Lobby"
            )

            if explicit_toilet:
                target_toilet = explicit_toilet
                dist = 0
                if effective_origin_id != explicit_toilet["id"]:
                    r = self.routing_service.get_shortest_route(effective_origin_id, explicit_toilet["id"])
                    if r.get("status") == "success":
                        dist = r.get("total_distance", 0)
            else:
                target_toilet, dist, _ = self._find_nearest_facility(effective_origin_id, "toilet")

            if target_toilet:
                session_mem["last_destination"] = target_toilet
                session_mem["direction_destination"] = target_toilet
                session_mem["direction_origin"] = origin_override
                session_mem["last_building"] = target_toilet.get("building")

                if self._is_navigation_command(msg_lower):
                    return None

                session_mem["awaiting_direction_confirmation"] = True
                t_bld = target_toilet.get("building", "FAIX")
                t_flr = target_toilet.get("floor", 1)
                summary_header = (
                    f"You are right outside the {t_bld}, Level {t_flr} Restroom!"
                    if (effective_origin_id == target_toilet["id"] or dist == 0)
                    else f"The closest/selected restroom is at {t_bld}, Level {t_flr} (approx. {dist}m from {effective_origin_name})."
                )
                return (
                    f"🚻 Toilet / Restroom Locations at FAIX\n\n"
                    f"{summary_header}\n\n"
                    f"Restroom positions are identical on all 4 levels (Levels 1–4):\n"
                    f"• Block A Lobby Washroom (east side of Block A Hub)\n"
                    f"• Left Wing South Washroom (end of Block E / B2 beside stairs, opposite Multimedia wing end)\n"
                    f"• Block B Mid Washroom (beside mid stairs, between BK 6/7 / AI Lab 3 / SKK and Prog Lab 1 / AI Lab 1 / Robotics)\n"
                    f"• Block C Mid Washroom (beside Block C mid stairs, between SE Lab 3 / DB Lab 1 / Network Lab 1 and BK 5 / Network Lab 2)\n"
                    f"• Block B South-End Washroom (south end beside stairs)\n\n"
                    f"Would you like walking directions to the {t_bld} Level {t_flr} Restroom, or tap Open 3D Interactive Map to view it in 3D?"
                )

        # -------------------------------------------------------------
        # 5. Surau / Prayer Room (Level 1 Main Lobby)
        # -------------------------------------------------------------
        if re.search(r'\b(surau|prayer room|musolla|solat)\b', msg_lower):
            session_mem["last_topic"] = "surau"
            surau_loc = self.repository.get("SURAU_BLOCK_A_L1")
            if surau_loc:
                session_mem["last_destination"] = surau_loc
                session_mem["direction_destination"] = surau_loc
                session_mem["last_building"] = surau_loc.get("building")
            if self._is_navigation_command(msg_lower):
                return None
            session_mem["awaiting_direction_confirmation"] = True
            return (
                "🕌 Surau / Prayer Room at FAIX\n\n"
                "The Surau is located on Level 1 inside the Block A Main Lobby (left side, right beside C-ACT).\n\n"
                "• Separate male and female prayer halls\n"
                "• Equipped with male and female ablution (wuduk) areas\n\n"
                "Would you like walking directions to the Block A Level 1 Surau, or tap Open 3D Interactive Map to see its 3D location?"
            )

        # -------------------------------------------------------------
        # 6. Stairwells (same positions across Levels 1-4)
        # -------------------------------------------------------------
        if re.search(r'\b(stair|stairs|staircase|stairwell|tangga)\b', msg_lower):
            session_mem["last_topic"] = "stairs"
            stair_loc = self._find_location_in_text(message)
            if not stair_loc or stair_loc.get("category") != "stairs":
                flr_m = re.search(r'\b(?:level|aras|floor|lv)\s*([1-4])\b', msg_lower)
                blk_m = re.search(r'\bblo(?:ck|k)\s+([a-e])\s*2?\b', msg_lower)
                f_num = int(flr_m.group(1)) if flr_m else 1
                b_let = blk_m.group(1).upper() if blk_m else "A"
                stair_loc = self.repository.get(f"STAIRS_BLOCK_{b_let}_L{f_num}")
            if stair_loc:
                session_mem["last_destination"] = stair_loc
                session_mem["direction_destination"] = stair_loc
                session_mem["last_building"] = stair_loc.get("building")
            if self._is_navigation_command(msg_lower):
                return None
            session_mem["awaiting_direction_confirmation"] = True
            s_bld = stair_loc.get("building", "Block A") if stair_loc else "Block A"
            s_flr = stair_loc.get("floor", 1) if stair_loc else 1
            return (
                "🪜 Stairwell Locations at FAIX\n\n"
                "Stair positions are identical across Levels 1 to 4:\n"
                "• Block A: Central stairs beside the Main Lobby lift\n"
                "• Block B / B2 (Inner Wings): Stairs at both upper wing ends, beside the Block B mid toilet, and at the Block B south end\n"
                "• Block C (Right Outer): Upper wing ends, beside the Block C mid toilet, and lower Block C stairwell\n"
                "• Block D & E (Left Wing): Upper wing ends, Block D mid corridor, and Left Wing south end beside the Block E/B2 toilet\n\n"
                f"Selected: {s_bld}, Level {s_flr} Stairs. Stairs, Lift, and Bridges act as movement pathways when navigating between levels and blocks (tap 🪜 Stairs beside ▶ Distance on the map), while Toilets and Surau are highlighted as 3D blocks. Would you like walking directions there, or tap Open 3D Interactive Map?"
            )

        # -------------------------------------------------------------
        # 7. Bridges & Skybridges (Levels 2-4 identical + All-Level ends)
        # -------------------------------------------------------------
        if re.search(r'\b(bridge|bridges|skybridge|skybridges|jambatan|jejantas|connecting walkway|cross block)\b', msg_lower):
            session_mem["last_topic"] = "bridge"
            br_loc = self._find_location_in_text(message)
            if not br_loc or br_loc.get("category") != "bridge":
                br_loc = self.repository.get("BRIDGE_CYBER_CLEAR_L2")
            if br_loc:
                session_mem["last_destination"] = br_loc
                session_mem["direction_destination"] = br_loc
                session_mem["last_building"] = br_loc.get("building")
            if self._is_navigation_command(msg_lower):
                return None
            session_mem["awaiting_direction_confirmation"] = True
            return (
                "🌉 Inter-Block Bridges & Skybridges at FAIX\n\n"
                "Bridges serve as active corridor pathways (highlighted along routes and animated during ▶ Distance) with identical positions across levels — Right Wing has 2 bridges (Upper & End-of-Block), and Left Wing has 2 bridges:\n"
                "• Left Wing Upper Skybridge (Levels 2–4): Directly in front of Cybersecurity Competence Center & FTMK CLeaR Room (Level 2), Multimedia Lab 4 & Wireless Lab (Level 3), and matching wing on Level 4\n"
                "• Right Wing Upper Bridge (Levels 2–4): Directly in front of AI Lab 3 & Database Lab 3 (Level 2), SKK Lab & Systems/Hardware Lab (Level 3), and AdViT Lab & Programming Lab 3 (Level 4)\n"
                "• End-of-Block Bridges (All Levels 1–4): Connect both wings at the Left Wing Toilet / Multimedia end and the Right Wing south end across Levels 1–4\n\n"
                "Would you like walking directions across one of these bridges, or tap Open 3D Interactive Map to follow the route?"
            )

        return None

    def _sanitize_reply_language(self, reply: str) -> str:
        """
        Detects if Ollama hallucinated in Indonesian / Malay when the user asked in English,
        and sanitizes it into clean English.
        """
        if not reply:
            return reply

        # Hallucination markers from small models specifically about library/escalator in FTMK
        indo_markers = [
            "perpustakaan fakultas", "fakultas informasi",
            "naik escalator", "koleksi buku", "bimbingan lebih lanjut"
        ]

        reply_lower = reply.lower()
        if any(marker in reply_lower for marker in indo_markers):
            # Replace hallucinated library / escalator response
            return (
                "ℹ️ **FTMK does not have a library or escalators inside the building.**\n\n"
                "• The main university library (**Perpustakaan Laman Hikmah**) is located at the central UTeM campus.\n"
                "• Within FTMK, study rooms are available at:\n"
                "  - **C-ACT** (Block A, Level 1)\n"
                "  - **Discussion Room** (Block A, Level 2)\n"
                "  - **Students' Common Room** (Block D, Level 1)\n\n"
                "Would you like walking directions to any of these locations?"
            )

        # Ensure no accidental mention of elevators/lifts in FTMK (FTMK only uses stairs)
        cleaned_reply = re.sub(r'\b(?:stairs\s+or\s+)?(?:elevator|escalator|lift)s?\b', 'stairs', reply, flags=re.IGNORECASE)
        cleaned_reply = re.sub(r'\bstairs\s+or\s+stairs\b', 'stairs', cleaned_reply, flags=re.IGNORECASE)
        return cleaned_reply

    def _suggest_related_rooms(self, query_text: str, limit: int = 3) -> List[Dict[str, Any]]:
        """Find up to `limit` unique real FAIX rooms related to `query_text`."""
        cleaned = (query_text or "").strip()
        if not cleaned or limit <= 0:
            return []

        results: List[Dict[str, Any]] = []
        seen_ids = set()

        def _add_candidate(loc: Optional[Dict[str, Any]]) -> None:
            if not loc or len(results) >= limit:
                return
            loc_id = loc.get("id") or loc.get("destination_id") or loc.get("name")
            if not loc_id or loc_id in seen_ids:
                return
            seen_ids.add(loc_id)
            results.append(loc)

        for item in self.repository.search(cleaned):
            _add_candidate(item)
            if len(results) >= limit:
                return results

        if self.recommendation_engine is not None:
            rec_res = self.recommendation_engine.recommend(query=cleaned)
            for rec in rec_res.get("recommendations", []):
                if rec.get("score", 0) < 12.0:
                    continue
                obj = self.repository.get(rec.get("destination_id")) or self.repository.search_by_name(rec.get("name", ""))
                _add_candidate(obj or rec)
                if len(results) >= limit:
                    return results

        stopwords = {
            "where", "is", "are", "the", "a", "an", "in", "at", "on", "to", "for", "of",
            "do", "you", "have", "there", "any", "got", "find", "cari", "kat", "mana",
            "mane", "di", "faix", "ftmk", "utem", "me", "show", "tell", "about",
            "room", "rooms", "lab", "labs", "makmal", "bilik", "place", "places",
        }
        keywords = [
            w for w in re.findall(r"[a-z0-9\-]+", cleaned.lower())
            if len(w) >= 2 and w not in stopwords
        ]
        for kw in keywords:
            for item in self.repository.search(kw):
                _add_candidate(item)
                if len(results) >= limit:
                    return results
            if self.recommendation_engine is not None:
                rec_res = self.recommendation_engine.recommend(query=kw)
                for rec in rec_res.get("recommendations", []):
                    if rec.get("score", 0) < 12.0:
                        continue
                    obj = self.repository.get(rec.get("destination_id")) or self.repository.search_by_name(rec.get("name", ""))
                    _add_candidate(obj or rec)
                    if len(results) >= limit:
                        return results

        return results

    def _check_non_existent_facility(self, message: str) -> Optional[Dict[str, Any]]:
        """
        Detects requests for facilities or room numbers that do not exist in FAIX/FTMK:
        - Non-existent numbered labs (AI Lab 5+, BK 8-12, SE Lab 4+, etc.)
        - Amenities outside FAIX/FTMK (ATM, bank, gym, swimming pool, dorm, lift, etc.)
        """
        msg_lower = message.lower().strip()

        # 1. AI Labs (FAIX/FTMK only has AI Labs 1, 2, 3, 4 in Block B, Level 2)
        ai_match = re.search(r'\b(?:makmal\s+)?(?:ai|artificial\s+intelligence)\s*(?:lab(?:oratory)?)?\s*([0-9]+)\b', msg_lower)
        if ai_match:
            num = int(ai_match.group(1))
            if num < 1 or num > 4:
                return {
                    "reply": (
                        f"We don't have AI Lab {num} at FAIX (AI Lab {num} does not exist here).\n\n"
                        f"FAIX only has **4 AI Labs**:\n"
                        f"• **AI Lab 1 & AI Lab 2** (Block B, Level 2)\n"
                        f"• **AI Lab 3 & AI Lab 4 (FAIX)** (Block B, Level 2)\n\n"
                        f"Would you like directions to one of these AI labs?"
                    ),
                    "intent": "LOCATION_QUERY",
                    "destination_id": None,
                }

        # 2. Programming Labs (FAIX/FTMK only has Prog Labs 1-4)
        prog_match = re.search(r'\b(?:makmal\s+)?(?:prog(?:ram(?:ming)?)?|pengaturcaraan)\s*(?:lab(?:oratory)?)?\s*([0-9]+)\b', msg_lower)
        if prog_match:
            num = int(prog_match.group(1))
            if num < 1 or num > 4:
                return {
                    "reply": (
                        f"We don't have Programming Lab {num} at FAIX (Programming Lab {num} does not exist here).\n\n"
                        f"FAIX only has **Programming Labs 1, 2, 3, and 4**:\n"
                        f"• **Programming Lab 1 & 2:** Block B, Level 1\n"
                        f"• **Programming Lab 3 & 4:** Block C, Level 4\n\n"
                        f"Which programming lab would you like to visit?"
                    ),
                    "intent": "LOCATION_QUERY",
                    "destination_id": None,
                }

        # 3. Software Engineering Labs (FAIX/FTMK only has SE Labs 1-3 in Block C, Level 1)
        se_match = re.search(r'\b(?:makmal\s+)?(?:soft(?:ware)?\s*eng(?:ineering)?|se|kejuruteraan\s+perisian)\s*(?:lab(?:oratory)?)?\s*([0-9]+)\b', msg_lower)
        if se_match:
            num = int(se_match.group(1))
            if num < 1 or num > 3:
                return {
                    "reply": (
                        f"We don't have Software Engineering Lab {num} at FAIX (Software Engineering Lab {num} does not exist here).\n\n"
                        f"FAIX only has **Software Engineering Labs 1, 2, and 3** (all located in **Block C, Level 1**).\n\n"
                        f"Would you like directions to one of them?"
                    ),
                    "intent": "LOCATION_QUERY",
                    "destination_id": None,
                }

        # 4. Database Labs (FAIX/FTMK only has DB Labs 1-3 in Block C, Level 2)
        db_match = re.search(r'\b(?:makmal\s+)?(?:data(?:base)?|db|pangkalan\s+data)\s*(?:lab(?:oratory)?)?\s*([0-9]+)\b', msg_lower)
        if db_match:
            num = int(db_match.group(1))
            if num < 1 or num > 3:
                return {
                    "reply": (
                        f"We don't have Database Lab {num} at FAIX (Database Lab {num} does not exist here).\n\n"
                        f"FAIX only has **Database Labs 1, 2, and 3** (all located in **Block C, Level 2**).\n\n"
                        f"Which database lab are you looking for?"
                    ),
                    "intent": "LOCATION_QUERY",
                    "destination_id": None,
                }

        # 5. Multimedia Labs (FAIX/FTMK only has MM Labs 1-4 in Block D)
        mm_match = re.search(r'\b(?:makmal\s+)?(?:multi(?:media)?|mm)\s*(?:lab(?:oratory)?)?\s*([0-9]+)\b', msg_lower)
        if mm_match:
            num = int(mm_match.group(1))
            if num < 1 or num > 4:
                return {
                    "reply": (
                        f"We don't have Multimedia Lab {num} at FAIX (Multimedia Lab {num} does not exist here).\n\n"
                        f"FAIX has **Multimedia Labs 1, 2, 3, and 4**:\n"
                        f"• **Multimedia Lab 1 & 2:** Block D, Level 2\n"
                        f"• **Multimedia Lab 3 & 4:** Block D, Level 3\n\n"
                        f"Which multimedia lab do you need?"
                    ),
                    "intent": "LOCATION_QUERY",
                    "destination_id": None,
                }

        # 6. Network Labs (FAIX/FTMK only has Network Labs 1 & 2)
        net_match = re.search(r'\b(?:makmal\s+)?(?:net(?:work)?|rangkaian)\s*(?:lab(?:oratory)?)?\s*([0-9]+)\b', msg_lower)
        if net_match:
            num = int(net_match.group(1))
            if num < 1 or num > 2:
                return {
                    "reply": (
                        f"We don't have Network Lab {num} at FAIX (Network Lab {num} does not exist here).\n\n"
                        f"FAIX only has **Network Labs 1 and 2**:\n"
                        f"• **Network Lab 1:** Block C, Level 3\n"
                        f"• **Network Lab 2:** Block C, Level 2\n\n"
                        f"Would you like directions to either of them?"
                    ),
                    "intent": "LOCATION_QUERY",
                    "destination_id": None,
                }

        # 7. Bilik Kuliah / Lecture Rooms (BK 1-7, 13, 14, 15, 16 exist; 8-12 and 17+ DO NOT)
        bk_match = re.search(r'\b(?:bilik\s*kuliah|lec(?:ture)?\s*room|bk)\s*([0-9]+)\b', msg_lower)
        if bk_match:
            num = int(bk_match.group(1))
            valid_bks = {1, 2, 3, 4, 5, 6, 7, 13, 14, 15, 16}
            if num not in valid_bks:
                return {
                    "reply": (
                        f"We don't have Bilik Kuliah {num} (BK {num}) at FAIX (BK {num} does not exist here).\n\n"
                        f"Available Bilik Kuliah at FAIX are:\n"
                        f"• **Block C (Level 1):** BK 1, BK 2, BK 3, BK 4, BK 5\n"
                        f"• **Block B (Level 1):** BK 6, BK 7\n"
                        f"• **Block E (Level 1):** BK 13\n"
                        f"• **Block D (Level 1):** BK 14\n"
                        f"• **Block B (Levels 3 & 4):** BK 15, BK 16\n"
                        f"• **Seminar Hall (Dewan Seminar):** Block A, Level 4\n"
                        f"• **Mini Theatre (Teater Mini):** Block D, Level 3\n\n"
                        f"Which room are you looking for?"
                    ),
                    "intent": "LOCATION_QUERY",
                    "destination_id": None,
                }

        # 8. Dewan Kuliah (DK) - NOT inside FAIX/FTMK!
        # Located at Kompleks Dewan Kuliah (Lecture Hall Complex) next to Dewan Canselor.
        dk_match = re.search(r'\b(?:dewan\s*kuliah|dk)\s*([0-9]*)\b', msg_lower)
        if dk_match:
            dk_num = dk_match.group(1).strip()
            num_str = f" {dk_num}" if dk_num else ""
            return {
                "reply": (
                    f"We don't have Dewan Kuliah{num_str} (DK{num_str}) at FAIX.\n\n"
                    f"All **Dewan Kuliah (DK)** lecture halls are located at the **Kompleks Dewan Kuliah (Lecture Hall Complex)** "
                    f"next to **Dewan Canselor** on the central UTeM campus.\n\n"
                    f"Inside FAIX, classes are held in **Bilik Kuliah (BK 1–7, BK 13–16)**, "
                    f"**Dewan Seminar (Seminar Hall)** in Block A, and **Teater Mini** in Block D.\n\n"
                    "Which room or facility inside FAIX are you looking for?"
                ),
                "intent": "LOCATION_QUERY",
                "destination_id": None,
            }

        # 9. Non-campus amenities (only check if user is inquiring about finding amenities on campus)
        is_amenity_query = any(re.search(p, msg_lower) for p in [
            r'\bwhere\b', r'\bhow\s+to\b', r'\bany\b', r'\bgot\b', r'\bis\s+there\b',
            r'\bare\s+there\b', r'\bdo\s+you\s+have\b', r'\bhave\s+(?:a|an|any)\b',
            r'\bada\b', r'\bkat\s+mana\b', r'\bdi\s+mana\b',
            r'\bfind\b', r'\bcari\b', r'\bnear\b', r'\blocation\b'
        ])
        if is_amenity_query and re.search(r'\b(atm|bank|cash machine|mesin atm)\b', msg_lower):
            return {
                "reply": (
                    "We don't have ATMs at FAIX.\n\n"
                    "The nearest ATMs (CIMB and Bank Islam) are located at the Student Affairs Building (HEPA) / Central Campus.\n\n"
                    "Is there a faculty facility or classroom you need help finding inside FAIX?"
                ),
                "intent": "FACILITY_INFO",
                "destination_id": None,
            }

        if is_amenity_query and re.search(r'\b(gym|gymnasium|swimming pool|kolam renang|stadium)\b', msg_lower):
            return {
                "reply": (
                    "We don't have sports or gym facilities at FAIX.\n\n"
                    "The university Gymnasium, Sports Complex, and swimming pool are located at the Central UTeM Campus.\n\n"
                    "Let me know if you need any directions within FAIX!"
                ),
                "intent": "FACILITY_INFO",
                "destination_id": None,
            }

        if is_amenity_query and re.search(r'\b(lift|elevator|escalator|eskalator)\b', msg_lower) and not self._find_location_in_text(message):
            return {
                "reply": (
                    "We don't have general-access elevators or escalators for students at FAIX.\n\n"
                    "Movement between levels uses the central Block A stairs and wing stairwells across Blocks B, C, D, and E (in the same positions on Levels 1–4), connected by bridges on Levels 2–4 and end-of-block walkways on all levels."
                ),
                "intent": "FACILITY_INFO",
                "destination_id": None,
            }

        return None

    def _handle_sequential_destinations(
        self, message: str, session_mem: Dict[str, Any], current_loc: str
    ) -> Optional[Dict[str, Any]]:
        """
        Handles multi-stop sequential requests:
        e.g. 'bring me to ai lab 4 but first I need to go to program lab first'
        e.g. 'first go to program lab then ai lab 4'
        """
        msg_clean = message.strip().rstrip("?.!,")

        # Pattern 1: "<dest_final> but first (go to) <dest_first> (first)"
        p1 = r'(?:bring\s+me\s+to|take\s+me\s+to|guide\s+me\s+to|lead\s+me\s+to|go\s+to|navigate\s+to)?\s*(.+?)\s+(?:but\s+first|before\s+that|before\s+this)\s+(?:i\s+need\s+to\s+go\s+to\s+|i\s+want\s+to\s+go\s+to\s+|go\s+to\s+|nak\s+pergi\s+ke\s+)?(.+?)(?:\s+first)?$'
        # Pattern 2: "first (go to) <dest_first> (and) then (go to) <dest_final>"
        p2 = r'^(?:first\s+(?:go\s+to\s+|i\s+need\s+to\s+go\s+to\s+|i\s+want\s+to\s+go\s+to\s+)?)(.+?)\s+(?:then|after\s+that|and\s+then)\s+(?:go\s+to\s+|proceed\s+to\s+)?(.+)$'
        # Pattern 3: "<dest_first> first (and) then <dest_final>"
        p3 = r'^(.+?)\s+first\s+(?:then|after\s+that|and\s+then)\s+(?:go\s+to\s+|proceed\s+to\s+)?(.+)$'

        match1 = re.search(p1, msg_clean, re.I)
        match2 = re.search(p2, msg_clean, re.I)
        match3 = re.search(p3, msg_clean, re.I)

        cand_first = None
        cand_final = None

        if match1:
            cand_final = match1.group(1).strip()
            cand_first = match1.group(2).strip()
        elif match2:
            cand_first = match2.group(1).strip()
            cand_final = match2.group(2).strip()
        elif match3:
            cand_first = match3.group(1).strip()
            cand_final = match3.group(2).strip()

        if not cand_first or not cand_final:
            return None

        # Clean filler words
        clean_filler = r'\b(please|pls|can you|bring me|take me|guide me|go to|i need to go to|i want to|nak pergi ke|first|then)\b'
        cand_first = re.sub(clean_filler, '', cand_first, flags=re.I).strip()
        cand_final = re.sub(clean_filler, '', cand_final, flags=re.I).strip()

        loc_first = self._find_location_in_text(cand_first)
        loc_final = self._find_location_in_text(cand_final)

        if not loc_first and not loc_final:
            return None

        # Case: Both locations are recognized
        if loc_first and loc_final:
            name1 = loc_first["name"]
            bld1 = loc_first.get("building", "FTMK")
            flr1 = loc_first.get("floor", 1)
            id1 = loc_first["id"]

            name2 = loc_final["name"]
            bld2 = loc_final.get("building", "FTMK")
            flr2 = loc_final.get("floor", 1)
            id2 = loc_final["id"]

            # Route Leg 1: current_loc -> loc_first
            leg1_calc = self.routing_service.get_shortest_route(current_loc, id1)
            dist1 = leg1_calc.get("total_distance", 0) if "status" in leg1_calc and leg1_calc["status"] == "success" else 0
            steps1 = "\n".join(f"{i+1}. {step}" for i, step in enumerate(leg1_calc.get("instructions", []))) if leg1_calc else ""

            # Route Leg 2: loc_first -> loc_final
            leg2_calc = self.routing_service.get_shortest_route(id1, id2)
            dist2 = leg2_calc.get("total_distance", 0) if "status" in leg2_calc and leg2_calc["status"] == "success" else 0

            if bld1 == bld2 and flr1 == flr2:
                leg2_note = f"Both rooms are on the same floor in **{bld1}, Level {flr1}** (~{dist2}m apart). Walk along the corridor to reach {name2}."
            elif bld1 == bld2:
                leg2_note = f"Both rooms are in **{bld1}**! Take the stairs between Level {flr1} and Level {flr2} (~{dist2}m walk) to reach {name2}."
            else:
                leg2_note = f"From {name1} ({bld1}), follow the covered walkways connecting to {bld2}, Level {flr2} (~{dist2}m walk)."

            reply = (
                f"🚶‍♂️ **Multi-Stop Route: {name1} ➔ {name2}:**\n\n"
                f"📍 **Stop 1:** {name1} ({bld1}, Level {flr1})\n"
                f"📍 **Stop 2:** {name2} ({bld2}, Level {flr2})\n\n"
                f"**Step 1: Walking to Stop 1 ({name1}) from {current_loc} ({dist1}m):**\n"
                f"{steps1}\n\n"
                f"**Step 2: Connecting to Stop 2 ({name2}):**\n"
                f"• {leg2_note}\n\n"
                f"Would you like walking directions starting directly from {name1} to {name2}?"
            )

            session_mem["last_destination"] = loc_final
            session_mem["direction_destination"] = loc_final
            session_mem["direction_origin"] = loc_first
            session_mem["last_building"] = bld2
            session_mem["awaiting_direction_confirmation"] = True

            return {
                "reply": reply,
                "intent": "GUIDANCE_REQUEST",
                "destination_id": id1,
                "confidence": 1.0,
                "entities": {
                    "destination": name1,
                    "category": loc_first.get("category"),
                    "building": bld1,
                },
                "handoff": {
                    "type": "NAVIGATION",
                    "start_id": current_loc,
                    "destination_id": id1,
                    "destination_name": name1,
                    "route": leg1_calc,
                },
                "route_info": leg1_calc,
                "recommendations": None,
                "error": None,
            }

        return None

    def _handle_faculty_overview(self, message: str) -> Optional[str]:
        """
        Handles general faculty / campus overview queries:
        e.g. 'what have in faix', 'tell me about faix', 'apa ada kat ftmk', etc.
        """
        preprocessed = CampusNLP.preprocess_text(message) if CampusNLP else message.lower().strip()
        msg_clean = re.sub(r'[^\w\s]', '', preprocessed).strip()

        overview_patterns = [
            r'\bwhat\s+(?:do\s+you\s+)?have\s+in\s+(?:the\s+)?(?:faix|ftmk|faculty|fakulti|campus)\b',
            r'\bin\s+(?:the\s+)?(?:faix|ftmk|faculty|fakulti)\s+what\s+(?:facility|facilities)\s+have\b',
            r'\bin\s+(?:the\s+)?(?:faix|ftmk|faculty|fakulti)\s+what\s+have\b',
            r'\bwhat\s+(?:facility|facilities)\s+(?:do\s+you\s+have|are\s+there|have)\s+in\s+(?:the\s+)?(?:faix|ftmk|faculty|fakulti)\b',
            r'\bwhat\s+is\s+in\s+(?:the\s+)?(?:faix|ftmk|faculty|fakulti)\b',
            r'\bwhat\s+are\s+in\s+(?:the\s+)?(?:faix|ftmk|faculty|fakulti)\b',
            r'\bwhat\s+does\s+(?:faix|ftmk|the\s+faculty)\s+have\b',
            r'\bwhats\s+in\s+(?:faix|ftmk|the\s+faculty)\b',
            r'\binformation\s+about\s+(?:faix|ftmk|the\s+faculty)\b',
            r'\binfo\s+about\s+(?:faix|ftmk|the\s+faculty)\b',
            r'\btell\s+me\s+about\s+(?:faix|ftmk|the\s+faculty)\b',
            r'\babout\s+(?:faix|ftmk)\b',
            r'\bfaculty\s+overview\b',
            r'\b(?:faix|ftmk)\s+overview\b',
            r'\bapa\s+ada\s+(?:kat|dekat|di|dalam)\s+(?:faix|ftmk|fakulti)\b',
            r'\bapa\s+kemudahan\s+(?:kat|dekat|di|dalam)\s+(?:faix|ftmk|fakulti)\b',
            r'\bsenarai\s+kemudahan\s+(?:faix|ftmk|fakulti)\b',
            r'\bfacilities\s+in\s+(?:the\s+)?(?:faix|ftmk|faculty)\b',
        ]

        is_match = any(re.search(p, msg_clean, re.I) for p in overview_patterns) or msg_clean in {
            "what have in faix", "what have in ftmk", "what have in faculty",
            "in faix what facility have", "in ftmk what facility have",
            "information about faix", "give information about faix", "info about faix",
            "tell me about faix", "about faix",
            "information about ftmk", "give information about ftmk", "info about ftmk",
            "tell me about ftmk", "about ftmk",
            "apa ada kat faix", "apa ada di faix", "apa ada dalam faix",
            "apa ada kat ftmk", "apa ada di ftmk", "apa ada dalam ftmk",
            "apa kemudahan di faix", "apa kemudahan di ftmk",
            "facilities in faix", "facilities in ftmk",
        }

        if is_match:
            return (
                "🏛️ Overview of FAIX (Faculty of Artificial Intelligence & Cybersecurity)\n\n"
                "FAIX is organized across 5 interconnected blocks (Blocks A to E) spanning Levels 1 to 4:\n\n"
                "• Block A (Administration & Main Entrance)\n"
                "  - Level 1: Main Entrance / Lobby, C-ACT, Surau (beside C-ACT), Restrooms & Local Food Vendors (Nasi Lemak, Kuih & Drinks)\n"
                "  - Level 2 & 3: Discussion Rooms, Academic & Administrative Offices, Restrooms\n"
                "  - Level 4: Seminar Hall, Main Meeting Room & Restrooms\n\n"
                "• Block B (AI, Programming & Workshops)\n"
                "  - Level 1: Programming Labs 1 & 2, Bilik Kuliah 6 & 7, Bilik VIVA\n"
                "  - Level 2: AI Labs 1, 2, 3 & 4, Bridge to Database Lab 3 (Block C)\n"
                "  - Level 3 & 4: Robotics Lab, BITI Workshop, Bilik Kuliah 15 & 16, Bridges to Block C\n\n"
                "• Block C (Software, Databases & Networks)\n"
                "  - Level 1: Software Engineering Labs 1–3, Bilik Kuliah 1–5\n"
                "  - Level 2: Database Labs 1–3, Network Lab 2, Bridge to AI Lab 3 (Block B)\n"
                "  - Level 3: Systems and Hardware Lab, Network Lab 1, Bridges to Block B\n"
                "  - Level 4: Programming Labs 3 & 4, BITD Workshop\n\n"
                "• Block D (Multimedia, Metaverse & Creative Tech)\n"
                "  - Level 1: Students' Common Room, Metaverse Studio, Bilik Kuliah 14\n"
                "  - Level 2 & 3: CLeaR Room, Multimedia Labs 1–4, VR Lab, Mini Theatre, Audio Recording Studios, Skybridge to Block E\n\n"
                "• Block E (Cybersecurity, CCNA & E-Sports)\n"
                "  - Level 1: Game Arena, Bilik Kuliah 13, MTDS Lab\n"
                "  - Level 2 & 3: Cybersecurity Competence Center, CCNA & Fiber Optic Labs, Wireless & Cloud Computing Labs\n\n"
                "• Shared Facilities (Same Positions Across Levels 1–4): Toilets in Block A Lobby, Left Wing South End (by Multimedia/Block E end), Block B Mid & End, and Block C Mid; Stairwells in every wing; plus End-of-Block Bridges on Levels 1–4.\n\n"
                "Would you like walking directions or details about any of these rooms or facilities?"
            )

        return None

    @staticmethod
    def _extract_toilet_anchor_candidate(message: str) -> Optional[str]:
        """
        Extracts a reference/anchor location from nearest-toilet queries such as:
        - 'find near toilet in ai lab' -> 'ai lab'
        - 'where is the nearest toilet from ai lab 1' -> 'ai lab 1'
        - 'toilet near ai lab 2' -> 'ai lab 2'
        - 'i am at ai lab 1, find near toilet' -> 'ai lab 1'
        Returns None if no anchor text is present.
        """
        preprocessed = CampusNLP.preprocess_text(message) if CampusNLP else message.lower().strip()
        msg_clean = re.sub(r'[?!.,]+$', '', preprocessed).strip()

        toilet_noun = r'(?:toilet|toilets|restroom|restrooms|washroom|washrooms|tandas|bilik\s*air|jamban|lavatory|wc)'
        prox_mod = r'(?:near(?:by)?|nearest|closest|terdekat|paling\s+dekat|around|beside|next\s+to|close\s+to|dekat(?:\s+dengan)?|berdekatan(?:\s+dengan)?|sebelah)'
        prep = r'(?:in|at|on|near(?:by)?|beside|by|around|from|to|with|kat|di|dari|dekat(?:\s+dengan)?|berdekatan(?:\s+dengan)?|sebelah)'

        # Pattern 1: "... <toilet> [near/nearest] <prep> <anchor>"
        m1 = re.search(
            rf'\b{toilet_noun}\b(?:\s+{prox_mod})?\s+{prep}\s+(?:the\s+|a\s+|an\s+)?(.+?)$',
            msg_clean,
            re.IGNORECASE,
        )
        if m1:
            cand = m1.group(1).strip()
            cand = re.sub(r'^(?:my\s+(?:class|lab|room)\s+(?:at|in)\s+)', '', cand, flags=re.I).strip()
            cand = re.sub(r'\s+(?:please|pls|right\s+now|now)$', '', cand, flags=re.I).strip()
            if cand:
                return cand

        # Pattern 2: "(i am at/in/from) <anchor> ... <toilet>"
        m2 = re.search(
            rf'^(?:i\s+am\s+(?:at|in)|i\'?m\s+(?:at|in)|currently\s+(?:at|in)|at|in|from|dari|kat|di)\s+(?:the\s+|a\s+)?(.+?)(?:\s*,\s*|\s+)(?:where|find|cari|show|take|bring|guide|what|is|any|got|nearest|near|closest|{toilet_noun})\b',
            msg_clean,
            re.IGNORECASE,
        )
        if m2:
            cand = m2.group(1).strip()
            if cand and not re.search(rf'\b{toilet_noun}\b', cand, re.I):
                return cand

        return None

    def _handle_nearest_facility_query(
        self, message: str, session_mem: Dict[str, Any], current_loc: str
    ) -> Optional[Dict[str, Any]]:
        """
        Handles nearest-toilet queries (e.g., 'find near toilet', 'find near toilet in ai lab',
        'take me to nearest toilet in ai lab', 'toilet near ai lab 2') by resolving any anchor
        room as the starting origin and routing to the nearest toilet via Dijkstra.
        """
        preprocessed = CampusNLP.preprocess_text(message) if CampusNLP else message.lower().strip()
        msg_lower = preprocessed.lower().strip()
        raw_lower = message.lower().strip()

        toilet_re = r'\b(toilet|toilets|restroom|restrooms|washroom|washrooms|tandas|bilik\s*air|jamban|lavatory|wc)\b'
        if not re.search(toilet_re, msg_lower) and not re.search(toilet_re, raw_lower):
            return None
        if re.search(r'\b(bridge|bridges|skybridge|skybridges|jambatan|jejantas)\b', msg_lower):
            return None

        # Keep explicit pairwise comparisons like "is Block A toilet near BK 1?" for _handle_proximity_comparison
        if re.match(r'^\s*(?:is|are|adakah)\s+(?:the\s+)?(?:block|blok)\s+[a-e]\b', msg_lower):
            return None

        has_prox_or_find = bool(re.search(
            r'\b(find|cari|search|looking\s+for|near|nearby|nearest|closest|close\s+to|beside|next\s+to|around|dekat|berdekatan|sebelah|terdekat|paling\s+dekat)\b',
            f"{msg_lower} {raw_lower}",
        ))
        anchor_text = self._extract_toilet_anchor_candidate(message)

        # Trigger if user asked to find/near/nearest toilet OR anchored a toilet query to a room/location
        if not has_prox_or_find and not anchor_text:
            return None

        # Generic words that refer to "where I am / campus in general" rather than a specific room anchor
        generic_anchors = {
            "here", "sini", "me", "faix", "ftmk", "utem", "campus", "building",
            "this building", "this area", "area", "this floor", "my location", "current location"
        }

        origin_id = current_loc
        anchor_loc: Optional[Dict[str, Any]] = None
        explicit_block_level_toilet: Optional[Dict[str, Any]] = None

        if anchor_text and anchor_text.lower() not in generic_anchors:
            # Check if anchor_text is purely "block B" or "block B level 2"
            blk_lvl_m = re.fullmatch(
                r'(?:the\s+)?(?:block|blok)\s+([a-e])(?:\s*(?:level|lv|floor|aras|tingkat)\s*([1-4]))?',
                anchor_text.strip(),
                re.I,
            )
            if blk_lvl_m:
                blk = blk_lvl_m.group(1).upper()
                flr = int(blk_lvl_m.group(2)) if blk_lvl_m.group(2) else 1
                explicit_block_level_toilet = self.repository.get(f"TOILET_BLOCK_{blk}_L{flr}")
                anchor_loc = self._find_location_in_text(f"block {blk}")
                if anchor_loc and flr != anchor_loc.get("floor"):
                    # Use corridor on that block+level as starting point if level was given
                    corridor_id = f"CORRIDOR_{blk}_L{flr}"
                    if corridor_id in self.routing_service.nodes:
                        origin_id = corridor_id
                    else:
                        origin_id = anchor_loc["id"]
                elif anchor_loc:
                    origin_id = anchor_loc["id"]
            else:
                anchor_loc = self._find_location_in_text(anchor_text)
                if anchor_loc and anchor_loc.get("category") != "toilet":
                    origin_id = anchor_loc["id"]
                elif anchor_loc and anchor_loc.get("category") == "toilet":
                    explicit_block_level_toilet = anchor_loc
                else:
                    # Anchor text was specified (e.g. "kernel room") but not found in FAIX
                    fallback_toilet, _, _ = self._find_nearest_facility(current_loc, "toilet")
                    session_mem["last_topic"] = "toilet"
                    if fallback_toilet:
                        session_mem["last_destination"] = fallback_toilet
                        session_mem["direction_destination"] = fallback_toilet
                        session_mem["direction_origin"] = None
                        session_mem["awaiting_direction_confirmation"] = True
                    reply_text = (
                        f"📍 I couldn't recognize **'{anchor_text}'** as a location in FAIX.\n\n"
                        f"Would you like walking directions to the nearest restroom from the **Main Entrance** instead?"
                    )
                    return {
                        "reply": reply_text,
                        "intent": "LOCATION_QUERY",
                        "destination_id": fallback_toilet["id"] if fallback_toilet else None,
                        "confidence": 1.0,
                        "entities": {
                            "destination": fallback_toilet["name"] if fallback_toilet else None,
                            "category": "toilet",
                            "building": fallback_toilet.get("building") if fallback_toilet else None,
                        },
                        "handoff": None,
                        "route_info": None,
                        "recommendations": None,
                        "error": None,
                    }

        if explicit_block_level_toilet:
            target_toilet = explicit_block_level_toilet
        else:
            target_toilet, _, _ = self._find_nearest_facility(origin_id, "toilet")

        if not target_toilet:
            return None

        session_mem["last_destination"] = target_toilet
        session_mem["direction_destination"] = target_toilet
        session_mem["direction_origin"] = anchor_loc if (anchor_loc and anchor_loc.get("category") != "toilet") else None
        session_mem["last_building"] = target_toilet.get("building")
        session_mem["last_topic"] = "toilet"
        session_mem["awaiting_direction_confirmation"] = False

        return self._build_walking_directions_response(origin_id, target_toilet)

    def _handle_proximity_comparison(
        self, message: str, session_mem: Dict[str, Any]
    ) -> Optional[Dict[str, Any]]:
        """
        Handles pairwise proximity inquiries between two locations:
        e.g. 'kernel room near with bk1?', 'is ai lab 1 near bk1?', 'adakah bilik seminar dekat bilik viva', etc.
        Detects if either location is non-existent in FTMK and explains clearly.
        """
        preprocessed = CampusNLP.preprocess_text(message) if CampusNLP else message.strip()
        msg_clean = preprocessed.rstrip("?.!,")

        # Never treat navigation commands ("guide me to stairs near AI Lab 1") or "where is X near Y"
        # as a yes/no proximity comparison between two rooms.
        if self._is_navigation_command(message) or re.match(r'^\s*(?:where|kat\s+man[ae]|di\s+mana)\b', msg_clean, re.I):
            return None

        # Patterns matching pairwise comparison:
        # 1. "(is) <A> near/close to/beside (with/to) <B>"
        # 2. "(are) <A> and <B> near/close/beside"
        # 3. "<A> dekat / berdekatan / sebelah (dengan) <B>"
        prox_pattern1 = r'^(?:is\s+|adakah\s+)?(.+?)\s+(?:is\s+)?(?:near|nearby|close\s+to|close|beside|next\s+to|adjacent\s+to|sebelah|dekat(?:\s+dengan)?|berdekatan(?:\s+dengan)?)\s+(?:with\s+|to\s+|and\s+|dan\s+|dgn\s+)?(.+)$'
        prox_pattern2 = r'^(?:are\s+|adakah\s+)?(.+?)\s+(?:and|dan|with|dengan)\s+(.+?)\s+(?:near|close|close\s+to|beside|next\s+to|adjacent|sebelah|dekat|berdekatan)$'

        match = re.search(prox_pattern1, msg_clean, re.I)
        if not match:
            match = re.search(prox_pattern2, msg_clean, re.I)

        if not match:
            return None

        cand_a = match.group(1).strip()
        cand_b = match.group(2).strip()

        # Filter out question words if accidentally captured
        strip_words = r'^(?:is\s+there\s+any|is\s+|there\s+|any\s+|the\s+)'
        cand_a = re.sub(strip_words, '', cand_a, flags=re.I).strip()
        strip_end = r'\s+(?:ke|kah)$'
        cand_b = re.sub(strip_end, '', cand_b, flags=re.I).strip()

        # Never treat search verbs ("find near toilet") or generic facility lookups ("toilet near AI Lab 2")
        # as pairwise room comparisons.
        if re.match(r'^(?:find|cari|search|look|looking|show|need|want|got|get)\b', cand_a, re.I):
            return None
        if re.fullmatch(
            r'(?:the\s+|a\s+|an\s+)?(?:toilet|toilets|restroom|restrooms|washroom|washrooms|tandas|bilik\s*air|wc|surau|musolla|prayer\s*room|stair|stairs|staircase|tangga)',
            cand_a,
            re.I,
        ):
            return None

        # If cand_a is a question word like "what" or "what is", this is a general surrounding query, not pairwise!
        if cand_a.lower() in {"what", "what is", "whats", "what are", "which", "apa", "apa ada", "ada apa", "which room", "which facility"}:
            return None

        loc_a = self._find_location_in_text(cand_a)
        loc_b = self._find_location_in_text(cand_b)

        # Case 1: Both locations DO NOT exist in FTMK — only answer as FTMK error if query has campus context
        if not loc_a and not loc_b:
            has_campus_context = bool(re.search(
                r'\b(ftmk|utem|block|blok|lab|makmal|room|bilik|bk|dk|dewan|seminar|viva|c-act|cact|surau|toilet|cafe|campus)\b',
                msg_clean,
                re.I
            ))
            if not has_campus_context:
                return None
            reply = (
                f"❌ Neither **'{cand_a.title()}'** nor **'{cand_b.title()}'** were recognized as facilities in FTMK.\n\n"
                f"FTMK consists of 5 academic blocks (Blocks A to E) across Levels 1 to 4. "
                f"Could you verify the room names you are searching for?"
            )
            return {
                "reply": reply,
                "intent": "LOCATION_QUERY",
                "destination_id": None,
                "confidence": 1.0,
                "entities": {"destination": None, "category": None, "building": None},
                "handoff": None,
                "route_info": None,
                "recommendations": None,
                "error": None,
            }

        # Case 2: Cand A does NOT exist, but Loc B DOES exist (Exact match for 'kernel room near with bk1?')
        if not loc_a and loc_b:
            b_name = loc_b["name"]
            b_bld = loc_b.get("building", "FTMK")
            b_flr = loc_b.get("floor", 1)

            # Get neighbors of B
            neighbors = [
                l["name"] for l in self.repository.filter_by_building(b_bld)
                if l.get("floor") == b_flr and l["id"] != loc_b["id"]
            ]
            neighbor_snippet = ""
            if neighbors:
                neighbor_snippet = f"\nAlong the same corridor in {b_bld}, Level {b_flr}, you will find:\n" + "\n".join(f"• **{n}**" for n in neighbors[:4])

            reply = (
                f"❌ **'{cand_a.title()}' does not exist in FTMK.**\n\n"
                f"**{b_name}** is located in **{b_bld}, Level {b_flr}**.{neighbor_snippet}\n\n"
                f"Would you like walking directions to {b_name}?"
            )
            session_mem["last_destination"] = loc_b
            session_mem["direction_destination"] = loc_b
            session_mem["last_building"] = b_bld
            session_mem["awaiting_direction_confirmation"] = True

            return {
                "reply": reply,
                "intent": "LOCATION_QUERY",
                "destination_id": loc_b["id"],
                "confidence": 1.0,
                "entities": {
                    "destination": b_name,
                    "category": loc_b.get("category"),
                    "building": b_bld,
                },
                "handoff": None,
                "route_info": None,
                "recommendations": None,
                "error": None,
            }

        # Case 3: Loc A DOES exist, but Cand B does NOT exist
        if loc_a and not loc_b:
            a_name = loc_a["name"]
            a_bld = loc_a.get("building", "FTMK")
            a_flr = loc_a.get("floor", 1)

            neighbors = [
                l["name"] for l in self.repository.filter_by_building(a_bld)
                if l.get("floor") == a_flr and l["id"] != loc_a["id"]
            ]
            neighbor_snippet = ""
            if neighbors:
                neighbor_snippet = f"\nAlong the same corridor in {a_bld}, Level {a_flr}, you will find:\n" + "\n".join(f"• **{n}**" for n in neighbors[:4])

            reply = (
                f"❌ **'{cand_b.title()}' does not exist in FTMK.**\n\n"
                f"**{a_name}** is located in **{a_bld}, Level {a_flr}**.{neighbor_snippet}\n\n"
                f"Would you like walking directions to {a_name}?"
            )
            session_mem["last_destination"] = loc_a
            session_mem["direction_destination"] = loc_a
            session_mem["last_building"] = a_bld
            session_mem["awaiting_direction_confirmation"] = True

            return {
                "reply": reply,
                "intent": "LOCATION_QUERY",
                "destination_id": loc_a["id"],
                "confidence": 1.0,
                "entities": {
                    "destination": a_name,
                    "category": loc_a.get("category"),
                    "building": a_bld,
                },
                "handoff": None,
                "route_info": None,
                "recommendations": None,
                "error": None,
            }

        # Case 4: BOTH locations exist in FTMK!
        a_id = loc_a["id"]
        b_id = loc_b["id"]
        a_name = loc_a["name"]
        b_name = loc_b["name"]
        a_bld = loc_a.get("building", "FTMK")
        a_flr = loc_a.get("floor", 1)
        b_bld = loc_b.get("building", "FTMK")
        b_flr = loc_b.get("floor", 1)

        route_calc = self.routing_service.get_shortest_route(a_id, b_id)
        dist = route_calc.get("total_distance", 0) if "status" in route_calc and route_calc["status"] == "success" else 0

        if a_id == b_id:
            reply = f"📍 **{a_name}** and **{b_name}** refer to the same location!"
        elif a_bld == b_bld and a_flr == b_flr:
            reply = (
                f"✅ **Yes, {a_name} and {b_name} are very close to each other!**\n\n"
                f"Both are situated along the same corridor in **{a_bld}, Level {a_flr}** "
                f"(approximately **{dist}m** apart).\n\n"
                f"Would you like walking directions between them?"
            )
        elif a_bld == b_bld and a_flr != b_flr:
            reply = (
                f"📍 **{a_name} and {b_name} are in the same block ({a_bld}), but on different levels:**\n"
                f"• **{a_name}:** Level {a_flr}\n"
                f"• **{b_name}:** Level {b_flr}\n\n"
                f"Walking distance between them is approximately **{dist}m** (accessible via the central stairs of {a_bld}).\n\n"
                f"Would you like walking directions between them?"
            )
        else:
            reply = (
                f"📍 **No, they are located in different blocks:**\n"
                f"• **{a_name}:** {a_bld}, Level {a_flr}\n"
                f"• **{b_name}:** {b_bld}, Level {b_flr}\n\n"
                f"Walking distance between them is approximately **{dist}m**.\n\n"
                f"Would you like walking directions between them?"
            )

        session_mem["last_destination"] = loc_b
        session_mem["direction_destination"] = loc_b
        session_mem["direction_origin"] = loc_a
        session_mem["awaiting_direction_confirmation"] = True

        return {
            "reply": reply,
            "intent": "FACILITY_INFO",
            "destination_id": b_id,
            "confidence": 1.0,
            "entities": {
                "destination": b_name,
                "category": loc_b.get("category"),
                "building": b_bld,
            },
            "handoff": None,
            "route_info": None,
            "recommendations": None,
            "error": None,
        }

    def _handle_surrounding_query(
        self, message: str, session_mem: Dict[str, Any]
    ) -> Optional[Dict[str, Any]]:
        """
        Handles queries asking what is around, near, beside, or surrounding a location:
        e.g. 'what surrond ai 1', 'what is near AI Lab 1', 'apa ada dekat bilik viva', etc.
        """
        # Apply campus speech & acoustic preprocessing if available
        processed_msg = CampusNLP.preprocess_text(message) if CampusNLP else message
        msg_lower = processed_msg.lower().strip()
        raw_lower = message.lower().strip()

        surround_kws = [
            "surround", "surrounds", "surrounding", "surrond", "suround",
            "around", "near", "nearby", "beside", "next to", "adjacent", "close to",
            "sebelah", "dekat", "berdekatan", "sekitar", "keliling", "apa ada dekat", "ada apa dekat"
        ]

        if not any(kw in msg_lower or kw in raw_lower for kw in surround_kws):
            return None
        if self._is_navigation_command(message) or re.search(
            r'\b(toilet|toilets|restroom|washroom|tandas|wc|surau|musolla|prayer|stair|stairs|staircase|tangga|bridge|skybridge|jambatan)\b',
            msg_lower,
        ):
            return None

        # Clean filler surrounding words to isolate the location name
        cleaned_text = re.sub(
            r'\b(what|what is|whats|what are|which|facilities|rooms?|labs?|class(?:es)?|glass(?:es)?|does|do|have|has|is|are|in|at|on|the|a|an|area|neighboring|neighbouring|surround|surrounds|surrounding|surrond|suround|around|near|nearby|beside|next to|adjacent|close to|sebelah|dekat|berdekatan|sekitar|keliling|apa ada|ada apa|show me|tell me|is there|ada)\b',
            '',
            msg_lower,
            flags=re.I
        ).strip()
        cleaned_text = re.sub(r'\s+', ' ', cleaned_text).strip()

        target_loc = (
            self._find_location_in_text(cleaned_text)
            or self._find_location_in_text(processed_msg)
            or self._find_location_in_text(message)
        )
        # Only fall back to session memory if user did not specify an unrelated entity (e.g. "what is near it/there?")
        if not target_loc and (
            not cleaned_text
            or re.match(r'^(?:it|there|here|this|that|this\s+room|that\s+room|situ|sana|sini)[\?\!\.]*$', cleaned_text, re.I)
        ):
            target_loc = session_mem.get("last_destination")

        if not target_loc:
            return None

        loc_id = target_loc["id"]
        loc_name = target_loc["name"]
        bld = target_loc.get("building", "Block B")
        flr = target_loc.get("floor", 2)

        # Find all other facilities in the same building on the same floor
        same_floor_locs = [
            loc for loc in self.repository.filter_by_building(bld)
            if loc.get("floor") == flr and loc["id"] != loc_id
        ]

        # Check for connecting bridges & shared facilities on this floor
        bridge_info = ""
        if bld in ("Block D", "Block E"):
            if flr in (2, 3, 4):
                bridge_info = "• Connecting Skybridges: Upper Bridge (Cybersecurity / CLeaR / Multimedia Lab 4) & End Bridge to Left Wing Toilet\n"
            else:
                bridge_info = "• End-of-Block Walkway: Connects Block D and Block E beside the Left Wing Toilet & Stairs\n"
        elif bld in ("Block B", "Block C"):
            if flr in (2, 3, 4):
                bridge_info = "• Connecting Bridges (2 Bridges): Upper Bridge (AI Lab 3 / Database Lab 3) & End-of-Block Bridge\n"
            else:
                bridge_info = "• Connecting Walkways: Mid Toilet & Stair corridor plus End-of-Block Bridge between Block B and Block C\n"

        disp_loc_name = CampusNLP.get_preferred_name(loc_name, prefer_english=True) if CampusNLP else loc_name
        if same_floor_locs or bridge_info:
            places_list = "\n".join(
                f"• **{CampusNLP.get_preferred_name(l['name'], prefer_english=True) if CampusNLP else l['name']}**"
                for l in same_floor_locs
            )
            reply = (
                f"🏢 **Facilities surrounding {disp_loc_name} ({bld}, Level {flr}):**\n\n"
                f"Along this corridor and on this same floor, you will find:\n"
                f"{places_list}\n"
                f"{bridge_info}\n"
                f"Would you like walking directions to any of these neighboring rooms?"
            )
        else:
            reply = (
                f"📍 **{disp_loc_name}** is situated in **{bld}, Level {flr}**.\n\n"
                f"Would you like walking directions to this room?"
            )

        session_mem["last_options_list"] = same_floor_locs
        session_mem["last_destination"] = target_loc
        session_mem["last_building"] = bld
        session_mem["direction_destination"] = target_loc
        session_mem["awaiting_direction_confirmation"] = True

        return {
            "reply": reply,
            "intent": "FACILITY_INFO",
            "destination_id": loc_id,
            "confidence": 1.0,
            "entities": {
                "destination": loc_name,
                "category": target_loc.get("category"),
                "building": bld,
            },
            "handoff": None,
            "route_info": None,
            "recommendations": None,
            "error": None,
        }

    def _handle_floor_level_query(
        self, message: str, session_mem: Dict[str, Any]
    ) -> Optional[Dict[str, Any]]:
        """
        Handles queries asking what is on a specific level / floor:
        e.g. 'what is on level 2', 'what's in block b level 1', 'apa ada kat tingkat 3', 'level 1 rooms'
        """
        msg_lower = message.lower().strip()
        floor_match = re.search(r'\b(?:level|aras|tingkat|floor)\s*([1-4])\b', msg_lower)
        if not floor_match:
            return None

        # Never intercept facility-specific queries ("show Tandas Aras 1 Blok A", "Block B Level 2 Stairs")
        if re.search(
            r'\b(toilet|toilets|restroom|restrooms|washroom|washrooms|tandas|bilik\s*air|wc|'
            r'surau|musolla|prayer\s*room|stair|stairs|staircase|stairwell|tangga|bridge|skybridge|jambatan|jejantas)\b',
            msg_lower,
        ):
            return None

        # Check if user is asking for facilities on that level (skip if query names a specific room like "Discussion Room Level 3")
        has_named_room = any(
            (part.strip().lower() in msg_lower or any(a.lower() in msg_lower for a in loc.get("aliases", []) if len(a) >= 5))
            for loc in self.repository.get_all()
            if loc.get("category") not in ("toilet", "stairs", "bridge", "surau")
            for part in loc["name"].split("/")
        )
        if has_named_room and not any(w in msg_lower for w in ["what", "ada", "list", "facilities", "which", "apa"]):
            return None
        is_inquiry = any(w in msg_lower for w in ["what", "ada", "show", "list", "tell", "rooms", "labs", "facilities", "which"]) or len(msg_lower.split()) <= 4
        if not is_inquiry:
            return None

        floor_num = int(floor_match.group(1))
        block_match = re.search(r'\bblo(?:ck|k)\s+([a-e])\b', msg_lower)

        if block_match:
            block_letter = block_match.group(1).upper()
            block_name = f"Block {block_letter}"
            locs = [
                l for l in self.repository.filter_by_building(block_name)
                if l.get("floor") == floor_num
            ]
            if not locs:
                return None

            session_mem["last_options_list"] = locs
            places = "\n".join(f"• **{l['name']}**" for l in locs)
            reply = (
                f"🏢 **Facilities on Level {floor_num} of {block_name}:**\n\n"
                f"{places}\n\n"
                f"Would you like walking directions to any of these rooms?"
            )
            return {
                "reply": reply,
                "intent": "FACILITY_INFO",
                "destination_id": None,
                "confidence": 1.0,
                "entities": {"destination": None, "category": "floor_overview", "building": block_name},
                "handoff": None,
                "route_info": None,
                "recommendations": None,
                "error": None,
            }

        else:
            # Query across ALL blocks for this level
            all_locs = [l for l in self.repository.get_all() if l.get("floor") == floor_num]
            if not all_locs:
                return None

            session_mem["last_options_list"] = all_locs
            by_bld: Dict[str, List[str]] = {}
            for l in all_locs:
                bld = l.get("building", "FTMK")
                by_bld.setdefault(bld, []).append(l["name"])

            lines = [f"🏢 **Overview of Facilities on Level {floor_num} across FTMK:**\n"]
            for bld in sorted(by_bld.keys()):
                rooms_summary = " • ".join(by_bld[bld][:4])
                more = f" *(+{len(by_bld[bld])-4} more)*" if len(by_bld[bld]) > 4 else ""
                lines.append(f"• **{bld}:** {rooms_summary}{more}")

            lines.append("\nWhich room or block would you like directions to?")
            return {
                "reply": "\n".join(lines),
                "intent": "FACILITY_INFO",
                "destination_id": None,
                "confidence": 1.0,
                "entities": {"destination": None, "category": "floor_overview", "building": None},
                "handoff": None,
                "route_info": None,
                "recommendations": None,
                "error": None,
            }

    def _handle_distance_time_query(
        self, message: str, session_mem: Dict[str, Any], current_loc: str
    ) -> Optional[Dict[str, Any]]:
        """
        Handles questions asking about distance, travel time, or effort:
        e.g. 'how far is it?', 'how long does it take?', 'is it far from here?', 'berapa minit nak sampai?', 'jauh tak?'
        """
        msg_lower = message.lower().strip()
        time_dist_patterns = [
            r'\bhow\s+far\b',
            r'\bhow\s+long\s+(?:to\s+walk|does\s+it\s+take|will\s+it\s+take)\b',
            r'\bhow\s+many\s+minutes\b',
            r'\bis\s+it\s+far\b',
            r'\bjauh\s+tak\b',
            r'\bjauh\s+ke\b',
            r'\bberapa\s+jauh\b',
            r'\bberapa\s+lama\b',
            r'\bberapa\s+minit\b',
            r'\bwalking\s+time\b',
            r'\bestimated\s+time\b',
        ]

        if not any(re.search(p, msg_lower) for p in time_dist_patterns):
            return None

        # Determine target destination: either mentioned in text or from context
        target_loc = self._find_location_in_text(message) or session_mem.get("direction_destination") or session_mem.get("last_destination")
        if not target_loc:
            return None

        target_id = target_loc["id"]
        target_name = target_loc["name"]
        bld = target_loc.get("building", "FTMK")
        flr = target_loc.get("floor", 1)

        route_calc = self.routing_service.get_shortest_route(current_loc, target_id)
        if "status" in route_calc and route_calc["status"] == "success":
            dist = route_calc.get("total_distance", 0)
            start_name = route_calc.get("start", current_loc)
            # Average walking speed ~ 65 meters per minute
            walking_mins = max(1, round(dist / 65)) if dist > 30 else 1

            if dist == 0:
                time_str = "You are already right outside this location!"
            elif dist <= 30:
                time_str = f"It's just **{dist}m** away — less than a 1-minute easy walk! You are practically right there."
            elif dist <= 75:
                time_str = f"It's approximately **{dist}m** away, which is about a **1 to 2 minute** easy walk."
            else:
                time_str = f"It is about **{dist}m** away, taking approximately **{walking_mins} minutes** of walking."

            reply = (
                f"⏱️ **Distance & Estimated Walking Time to {target_name}:**\n\n"
                f"• **Location:** {bld}, Level {flr}\n"
                f"• **From:** {start_name}\n"
                f"• **Estimate:** {time_str}\n\n"
                f"Would you like step-by-step walking directions there right now?"
            )

            session_mem["last_destination"] = target_loc
            session_mem["direction_destination"] = target_loc
            session_mem["awaiting_direction_confirmation"] = True

            return {
                "reply": reply,
                "intent": "FACILITY_INFO",
                "destination_id": target_id,
                "confidence": 1.0,
                "entities": {
                    "destination": target_name,
                    "category": target_loc.get("category"),
                    "building": bld,
                },
                "handoff": None,
                "route_info": None,
                "recommendations": None,
                "error": None,
            }

        return None

    def _handle_ordinal_selection(
        self, message: str, session_mem: Dict[str, Any], current_loc: str
    ) -> Optional[Dict[str, Any]]:
        """
        Handles user selecting an item from a previously presented list:
        e.g. 'take me to the first one', 'first room', 'the second one', 'number 1', 'no 2', 'yang pertama'
        """
        options = session_mem.get("last_options_list")
        if not options:
            return None

        msg_lower = message.lower().strip()
        ordinal_patterns = [
            (r'\b(?:the\s+)?(?:first|1st|number\s*1|no\s*1|nombor\s*1|pertama)\b', 0),
            (r'\b(?:the\s+)?(?:second|2nd|number\s*2|no\s*2|nombor\s*2|kedua)\b', 1),
            (r'\b(?:the\s+)?(?:third|3rd|number\s*3|no\s*3|nombor\s*3|ketiga)\b', 2),
            (r'\b(?:the\s+)?(?:fourth|4th|number\s*4|no\s*4|nombor\s*4|keempat)\b', 3),
            (r'\b(?:the\s+)?(?:fifth|5th|number\s*5|no\s*5|nombor\s*5|kelima)\b', 4),
        ]

        target_idx = None
        for pattern, idx in ordinal_patterns:
            if re.search(pattern, msg_lower):
                target_idx = idx
                break

        if target_idx is not None and target_idx < len(options):
            chosen = options[target_idx]
            session_mem["last_destination"] = chosen
            session_mem["direction_destination"] = chosen
            session_mem["last_building"] = chosen.get("building")
            session_mem["last_topic"] = chosen.get("category")
            session_mem["awaiting_direction_confirmation"] = False

            return self._build_walking_directions_response(current_loc, chosen)

        return None

    def _handle_conversational_questions(self, message: str) -> Optional[Dict[str, Any]]:
        """
        Handles natural conversational small-talk and common campus queries:
        - Greetings / introductions
        - Gratitude & farewells
        - Campus amenities: WiFi, printing, parking
        - Academic / administrative offices, Dean's office
        - Study & group work spaces
        - Bridges & inter-block walkways
        - Lost student triage
        - Bot personality & vending machines
        """
        msg_lower = message.lower().strip()
        msg_clean = re.sub(r'[^\w\s]', '', msg_lower).strip()

        # 0. Bot Identity & Introduction ("who are you", "can I know who are you", "what are you")
        if re.search(r'\b(?:who\s+are\s+you|who\s+r\s+u|can\s+i\s+know\s+who\s+are\s+you|tell\s+me\s+who\s+you\s+are|what\s+are\s+you|siapa\s+awak|kenal\s+awak)\b', msg_lower):
            return {
                "reply": (
                    "Hello! 👋 I am your AI Campus Guidance Assistant for FAIX (Faculty of Artificial Intelligence and Cybersecurity) "
                    "at Universiti Teknikal Malaysia Melaka (UTeM).\n\n"
                    "I can help you find rooms, computer and research labs (such as AI Lab 1–4 and Programming Labs), "
                    "Bilik Kuliah (BK 1–7, 13–16), administrative offices, or provide step-by-step walking directions across Blocks A to E.\n\n"
                    "How can I assist you today? 😊"
                ),
                "intent": "GREETING",
                "destination_id": None,
            }

        # 0.1 General Room Finding Offer ("can you help me find room", "help me find a room", "hai can you help me find room")
        if re.search(r'\b(?:help\s+(?:me\s+)?find\s+(?:a\s+)?(?:room|lab|bilik|makmal)|can\s+you\s+(?:help\s+me\s+)?find\s+(?:a\s+)?(?:room|lab)|cari\s+bilik|cari\s+makmal)\b', msg_lower) and not self._find_location_in_text(message):
            return {
                "reply": (
                    "Hello! I'd be happy to help you find any room, lab, or facility at FAIX! 😊\n\n"
                    "Which place are you looking for? For example:\n"
                    "• Labs: AI Lab 1, Programming Lab 2, Robotics Lab, Database Lab 1\n"
                    "• Classrooms: Bilik Kuliah 1 (BK 1), BK 6, Seminar Hall\n"
                    "• Facilities: C-ACT, Students' Common Room, Surau, or Lobby Food"
                ),
                "intent": "GENERAL_HELP",
                "destination_id": None,
            }

        # 0.2 Date & Time queries ("what date today", "what is today's date", "what time is it", "tarikh hari ini", "pukul berapa")
        if re.search(r'\b(?:what\s+(?:is\s+)?(?:today\'?s?\s+)?date(?:\s+today)?|today\'?s?\s+date|what\s+is\s+the\s+date|date\s+today|tarikh\s+hari\s+ini)\b', msg_lower):
            from datetime import datetime
            now_str = datetime.now().strftime("%A, %d %B %Y")
            return {
                "reply": f"📅 Today is {now_str}.",
                "intent": "GENERAL_HELP",
                "destination_id": None,
            }

        if re.search(r'\b(?:what\s+time\s+is\s+it|what\s+is\s+the\s+time|current\s+time|pukul\s+berapa|jam\s+berapa)\b', msg_lower):
            from datetime import datetime
            now_str = datetime.now().strftime("%I:%M %p")
            return {
                "reply": f"🕒 The current time is {now_str}.",
                "intent": "GENERAL_HELP",
                "destination_id": None,
            }

        # Out-of-system general queries (jokes, mathematics, coding, science, general knowledge, writing)
        # MUST ALWAYS flow through to Ollama so the assistant communicates with full Gen AI intelligence!
        has_campus_kw = bool(re.search(
            r'\b(faix|ftmk|utem|block\s+[a-e]|bilik|makmal|bk\s*\d|c-act|cact|surau|toilet|tandas|wifi|parking|dean|dekan|'
            r'place|places|spot|spots|eat|food|library|books|prayer|pray|meal|opening\s+hours|'
            r'printing\s+service|where\s+(?:can\s+i|to)\s+print|photostat|fotostat|cetak)\b',
            msg_lower
        ))
        is_general_ai_query = (not has_campus_kw) and (
            any(w in msg_lower for w in [
                "joke", "lawak", "kelakar", "math", "matematik", "calculate", "solve", "kira",
                "equation", "integral", "derivative", "code", "python", "programming", "software",
                "algorithm", "function", "variable", "database", "artificial intelligence", "machine learning",
                "gravity", "physics", "science", "chemistry",
                "biology", "history", "story", "poem", "puisi", "cerita", "weather", "cuaca", "who is",
                "what is a", "what is the", "what's a", "what's the",
                "what is the meaning", "explain", "how does", "translate", "write ", "email", "essay",
                "capital of", "movie", "song", "favorite", "favourite", "study effectively", "how to learn"
            ])
            or bool(re.search(r'\d+\s*[\+\-\*\/\^=]\s*\d+', msg_lower))
        )
        if is_general_ai_query:
            return None

        # 0.9 Visitor / New-user welcome concierge ("hi i'm new here", "first time at faix", "i am a visitor")
        is_visitor_or_new = bool(re.search(
            r'\b(?:i\'?m\s+new\s+here|i\s+am\s+new\s+here|new\s+(?:student|visitor|here)|'
            r'first\s+time\s+(?:here|at\s+faix|visiting|in\s+faix)|i\'?m\s+a\s+visitor|i\s+am\s+a\s+visitor|'
            r'just\s+visiting|first\s+day\s+(?:here|at\s+faix))\b',
            msg_lower,
        ))
        has_specific_nav_or_loc = bool(re.search(
            r'\b(?:where\s+is|directions?\s+to|take\s+me\s+to|how\s+to\s+get\s+to|find\s+(?:the\s+)?(?:room|lab|toilet|surau|office))\b',
            msg_lower,
        ))
        if is_visitor_or_new and not has_specific_nav_or_loc:
            return {
                "reply": (
                    "Welcome to FAIX (Faculty of Artificial Intelligence and Cybersecurity) at UTeM! 👋😊\n\n"
                    "I'm glad you're here—think of me as your friendly campus information desk. "
                    "FAIX is organized into 5 connected blocks (Blocks A to E, Levels 1 to 4):\n"
                    "• Block A: Main Entrance & Lobby, C-ACT, and Administrative / Dean's Offices\n"
                    "• Blocks B–E: AI & Computing Labs, Bilik Kuliah (lecture rooms), and student spaces\n\n"
                    "Where would you like to go first? I can give you step-by-step walking directions to any lab, classroom, office, Surau, or food spot!"
                ),
                "intent": "GREETING",
                "destination_id": None,
            }

        # 1. Greetings (fast-path only for standalone greetings)
        greetings = {"hi", "hai", "hello", "hey", "helo", "assalamualaikum", "salam", "selamat pagi", "selamat petang", "selamat tengahari", "good morning", "good afternoon", "good evening"}
        has_substantive = any(w in msg_lower for w in ["joke", "tell", "explain", "why", "code", "guide", "navigate"])
        
        is_pure_greeting = (msg_clean in greetings or (len(msg_clean.split()) <= 2 and any(msg_clean == g for g in greetings)))
        is_greeting_opener = any(msg_clean.startswith(g) for g in ["hi ", "hai ", "hello ", "hey ", "helo ", "assalamualaikum ", "salam "]) and not self._find_location_in_text(message) and any(w in msg_lower for w in ["help", "assist", "tolong", "bantu"])

        if (is_pure_greeting or is_greeting_opener) and not has_substantive:
            return {
                "reply": "Hello! Welcome to FAIX (Faculty of Artificial Intelligence and Cybersecurity), Universiti Teknikal Malaysia Melaka (UTeM). I am your AI campus assistant — ask me about labs, rooms, food, or step-by-step directions! 😊",
                "intent": "GREETING",
                "destination_id": None,
            }

        # 2. Thank you / Gratitude (standalone)
        thanks = {"thanks", "thank you", "terima kasih", "tq", "thx", "syukran", "much appreciated"}
        if (msg_clean in thanks or len(msg_clean.split()) <= 3 and any(t in msg_clean for t in thanks)) and not has_substantive:
            return {
                "reply": "You're very welcome! 😊 Feel free to ask whenever you need help finding rooms or navigating around FAIX. Have a great day!",
                "intent": "GENERAL_HELP",
                "destination_id": None,
            }

        # 3. Goodbye / Farewell (standalone)
        farewells = {"bye", "goodbye", "bye bye", "selamat tinggal", "jumpai lagi", "see you"}
        if msg_clean in farewells or (len(msg_clean.split()) <= 2 and any(f in msg_clean for f in farewells)):
            return {
                "reply": "Goodbye! Take care and have a wonderful day at FAIX! 👋",
                "intent": "GENERAL_HELP",
                "destination_id": None,
            }

        # Note: Bot personality, mood ("how are you"), and compliments flow through to Ollama
        # so the assistant speaks with dynamic AI intelligence like Gemini!

        # 5. WiFi
        if any(p in msg_lower for p in ["wifi", "wi-fi", "internet", "password wifi"]):
            return {
                "reply": (
                    "📶 **Campus Wi-Fi at FAIX:**\n\n"
                    "All blocks (A, B, C, D, E) are covered by university Wi-Fi:\n"
                    "• **eduroam:** Recommended for students and staff (log in with your UTeM email credentials).\n"
                    "• **UTeM-Guest:** For visitors (requires web portal registration).\n\n"
                    "Let me know if you need directions to any lab or study area!"
                ),
                "intent": "FACILITY_INFO",
                "destination_id": None,
            }

        # 6. Printing & Photostat (campus-specific only)
        if re.search(r'\b(where\s+(?:can\s+i|to)\s+print|printing\s+service|photostat|fotostat|cetak)\b', msg_lower) or (
            re.search(r'\b(print|printing)\b', msg_lower) and has_campus_kw
        ):
            return {
                "reply": (
                    "🖨️ **Printing & Photostat Services:**\n\n"
                    "Printing facilities for students are available at:\n"
                    "• **C-ACT (Creative & Activity Room):** Block A, Level 1\n"
                    "• **Campus Convenience Shop:** Central Student Center\n\n"
                    "Would you like walking directions to C-ACT in Block A?"
                ),
                "intent": "FACILITY_INFO",
                "destination_id": "B_A_L1_C_ACT",
            }

        # 7. Parking (word-boundary only so "park" doesn't match unrelated words)
        if re.search(r'\b(parking|tempat letak kereta|parkir|car park)\b', msg_lower):
            return {
                "reply": (
                    "🚗 **Parking Areas at FAIX:**\n\n"
                    "• **Student Parking:** Located in the open parking lots behind Block C and adjacent to Block E.\n"
                    "• **Staff & Visitor Parking:** Designated bays right in front of the **Main Entrance (Block A)**.\n"
                    "• **Motorcycle Parking:** Covered bays situated near the entrance of Block E and Block B."
                ),
                "intent": "FACILITY_INFO",
                "destination_id": "MAIN_ENTRANCE",
            }

        # 8. Administrative Offices / Dean / Lecturers
        if any(p in msg_lower for p in ["dean", "dekan", "pejabat dekan", "academic office", "pejabat akademik", "admin office", "pejabat pentadbiran", "lecturer", "pensyarah", "supervisor", "general office", "pejabat am", "bilik pensyarah"]):
            return {
                "reply": (
                    "🏢 **FAIX Administrative & Academic Offices (Block A):**\n\n"
                    "• **Dean's Office (Pejabat Dekan):** Block A, Level 3\n"
                    "• **Academic & Student Affairs Office:** Block A, Level 2\n"
                    "• **Administrative Discussion Room:** Block A, Level 3\n"
                    "• **Main Meeting Room & Seminar Hall:** Block A, Level 4\n\n"
                    "Lecturer consultation rooms are located on Levels 2 and 3 of Block A.\n\n"
                    "Would you like walking directions to the Block A administrative area?"
                ),
                "intent": "FACILITY_INFO",
                "destination_id": "MAIN_ENTRANCE",
            }

        # 9. Study Areas / Group Discussion / Assignment Spaces (must ask about a place/room, not a specific named room like "Discussion Area")
        if re.search(
            r'\b(?:where\s+(?:can\s+i|to)\s+study|study\s+(?:area|areas|room|rooms|spot|spots|place|places|space|spaces)|'
            r'(?:place|room|spot|area)\s+to\s+study|tempat\s+(?:belajar|study|bincang)|group\s+(?:work|discussion)|'
            r'buat\s+assignment|quiet\s+place|discussion\s+area|lepak\s+study)\b',
            msg_lower
        ) and not self._is_navigation_command(message) and not self._find_location_in_text(message):
            return {
                "reply": (
                    "📚 **Best Study & Group Discussion Areas at FAIX:**\n\n"
                    "• **C-ACT (Block A, Level 1):** Student computing & study lounge with air-conditioning, tables, and power outlets.\n"
                    "• **Discussion Rooms (Block A, Levels 2 & 3):** Dedicated rooms for group projects and academic discussion.\n"
                    "• **Students' Common Room (Block D, Level 1):** Relaxed lounge with couches, tables, and vending machines.\n\n"
                    "Would you like walking directions to C-ACT or the Discussion Room?"
                ),
                "intent": "FACILITY_INFO",
                "destination_id": "B_A_L1_C_ACT",
            }

        # Note: Bridges & inter-block walkways are handled dynamically in _handle_special_facilities
        # and RoutingService so destination_id and 3D map links resolve accurately.

        # 11. Lost / Confused Student Guidance
        if any(p in msg_lower for p in ["i am lost", "im lost", "i'm lost", "sesat", "dont know where i am", "don't know where i am", "help me find my way", "where am i"]):
            return {
                "reply": (
                    "🧭 **Don't worry at all—I'm right here to help you get your bearings!**\n\n"
                    "To figure out where you are right now:\n"
                    "1. Look at the nearest wall or doorway for the **Block Letter** (A, B, C, D, or E).\n"
                    "2. Check the stairwell or door sign for the **Level** (Level 1, 2, 3, or 4).\n"
                    "3. Or simply tell me any nearby room name you see (like Bilik Kuliah 1, AI Lab 1, or Main Entrance).\n\n"
                    "Share any room or block near you and where you'd like to go, and I'll walk you there step by step!"
                ),
                "intent": "GENERAL_HELP",
                "destination_id": None,
            }


        # 14. Vending machines & drinks
        if any(p in msg_lower for p in ["vending machine", "mesin layan diri", "air tin", "coffee machine", "beli air", "buy drink", "mineral water"]):
            return {
                "reply": (
                    "🥤 Drinks & Vending Machines at FAIX\n\n"
                    "• Drink Vending Machines: Located at the Students' Common Room (Block D, Level 1) and outside the Block A Main Lobby.\n"
                    "• Cold Drinks & Coffee: Freshly prepared by local food vendors at the Main Entrance (Block A, Level 1) during morning and lunch hours.\n\n"
                    "Would you like walking directions to the Students' Common Room or the Main Entrance?"
                ),
                "intent": "FACILITY_INFO",
                "destination_id": "B_D_L1_STUDENTS_COMMON_ROOM",
            }

        return None

    @staticmethod
    def _clean_display_reply(text: str) -> str:
        """Normalize user-facing replies: remove raw Markdown markers and map legacy FTMK label to FAIX."""
        if not text:
            return text
        cleaned = re.sub(r'^\s{0,3}#{1,4}\s+', '', text, flags=re.MULTILINE)
        cleaned = re.sub(r'\*\*(.+?)\*\*', r'\1', cleaned)
        cleaned = re.sub(r'(?<!\w)\*([^*\n]+?)\*(?!\w)', r'\1', cleaned)
        cleaned = cleaned.replace("**", "")
        cleaned = re.sub(
            r'\bFTMK\s*\(\s*Faculty of Information[^)]*\)',
            'FAIX (Faculty of Artificial Intelligence and Cybersecurity)',
            cleaned,
        )
        cleaned = re.sub(r'(?<!CLeaR\s)(?<!Clear\s)\bFTMK\b(?!\s+(?:CLeaR|Clear))', 'FAIX', cleaned)
        return cleaned

    async def handle_query(
        self, session_id: str, message: str, current_location_id: str = ""
    ) -> Dict[str, Any]:
        result = await self._handle_query_impl(
            session_id=session_id,
            message=message,
            current_location_id=current_location_id,
        )
        if isinstance(result, dict) and result.get("reply"):
            result["reply"] = self._clean_display_reply(result["reply"])
        return result

    async def _handle_query_impl(
        self, session_id: str, message: str, current_location_id: str = ""
    ) -> Dict[str, Any]:
        """
        Processes user natural language input via NLPModule.
        Enriches output with:
        - Real location lookup from KnowledgeBaseRepository
        - Calculated navigation path via RoutingService
        - AI destination ranking via RecommendationEngine
        - Conversational block, facility, and opening hours memory
        """
        session_id = session_id or "default"
        current_loc = (current_location_id or "").strip() or "MAIN_ENTRANCE"
        session_mem = self._get_memory(session_id)

        # Step -0.3: Casual conversational preambles ("ouhh I see", "oh i see", "ok i see", "alright", etc.)
        preamble_match = re.match(
            r'^(?:ouhh\s+i\s+see|oh\s+i\s+see|ok\s+i\s+see|ouhh\s+see|oh\s+see|alright|ah\s+okay|ouhh|ohh|hmm|well|so|okay)\s*,?\s*',
            message,
            re.I
        )
        if preamble_match:
            remainder = message[preamble_match.end():].strip()
            if remainder:
                message = remainder

        # Step -0.2: Check for change of mind ("actually take me to C-ACT instead", "wait no, where is AI Lab 1?")
        change_match = re.search(r'^(?:actually|instead|no\s+wait|wait\s+no|tak\s+jadi|tukar)\s*,?\s*(?:of\s+that\s*,?\s*)?', message, re.I)
        if change_match:
            session_mem["awaiting_direction_confirmation"] = False
            session_mem["direction_destination"] = None
            remainder = message[change_match.end():].strip()
            if remainder:
                message = remainder

        # Step -0.1: Quick ellipsis switching ("and BK2?", "how about lab 3?", "what about block c?")
        ellipsis_match = re.search(r'^(?:and|how\s+about|what\s+about|macam\s+mana\s+pula)\s+', message, re.I)
        if ellipsis_match:
            remainder = message[ellipsis_match.end():].strip()
            if remainder:
                message = remainder

        # Step -0.05: Reset direction confirmation if user is asking a new question or changing the subject
        is_aff_check = self._is_affirmative(message)
        is_nav_check = self._is_navigation_command(message)
        origin_from_check = re.search(
            r'\b(?:from|dari|dr|starting\s+from|start\s+from)\s+(.+)', message, re.IGNORECASE
        )
        if not is_aff_check and not is_nav_check and not origin_from_check and not self._is_negative(message):
            session_mem["awaiting_direction_confirmation"] = False
            session_mem["direction_destination"] = None

        # Step 0: Check for Negative Response ("no", "no thanks", "takpe", etc.)
        if self._is_negative(message) and session_mem.get("awaiting_direction_confirmation"):
            session_mem["awaiting_direction_confirmation"] = False
            reply_text = "No problem! Let me know if you need help with anything else in FTMK."
            self._record_nlp_turn(session_id, message, reply_text)
            return {
                "reply": reply_text,
                "intent": "GENERAL_HELP",
                "destination_id": None,
                "confidence": 1.0,
                "entities": {"destination": None, "category": None, "building": None},
                "handoff": None,
                "route_info": None,
                "recommendations": None,
                "session_id": session_id,
                "error": None,
            }

        # Step 0.08: Check for Sequential Multi-Stop Destinations ("bring me to X but first go to Y", "first go to Y then X")
        seq_res = self._handle_sequential_destinations(message, session_mem, current_loc)
        if seq_res:
            self._record_nlp_turn(session_id, message, seq_res["reply"], seq_res.get("entities"))
            seq_res["session_id"] = session_id
            return seq_res

        # Step 0.1: Check for explicit Origin-to-Destination routing ("from A to B", "between A and B", "what good jalan from A to B")
        orig_match, dest_match, orig_cand, dest_cand = self._extract_origin_and_destination(message)
        if orig_cand and dest_cand:
            # If user specified an origin and a generic toilet (no explicit block/level), pick nearest toilet to origin
            if orig_match and re.search(r'\b(toilet|toilets|restroom|restrooms|washroom|washrooms|tandas|bilik\s*air|wc)\b', dest_cand, re.I) and not re.search(r'\b(block\s+[a-e]|level\s*[1-4]|aras\s*[1-4])\b', dest_cand, re.I):
                nearest_t, _, _ = self._find_nearest_facility(orig_match["id"], "toilet")
                if nearest_t:
                    dest_match = nearest_t

            # Case 1: Both locations exist in FTMK
            if orig_match and dest_match:
                orig_id = orig_match["id"]
                dest_id = dest_match["id"]
                orig_name = orig_match["name"]
                dest_name = dest_match["name"]
                orig_bld = orig_match.get("building", "FTMK")
                orig_flr = orig_match.get("floor", 1)
                dest_bld = dest_match.get("building", "FTMK")
                dest_flr = dest_match.get("floor", 1)

                session_mem["last_destination"] = dest_match
                session_mem["direction_destination"] = dest_match
                session_mem["last_building"] = dest_bld
                session_mem["last_topic"] = dest_match.get("category")
                session_mem["awaiting_direction_confirmation"] = False

                conversational_intro = ""

                if orig_id == dest_id:
                    reply_text = f"📍 **{orig_name}** is already at your starting point! No walking needed."
                    route_calc = None
                    handoff = {
                        "type": "ARRIVED",
                        "start_id": orig_id,
                        "destination_id": dest_id,
                        "destination_name": dest_name,
                    }
                else:
                    route_calc = self.routing_service.get_shortest_route(orig_id, dest_id)
                    if "status" in route_calc and route_calc["status"] == "success":
                        dist = route_calc.get("total_distance", 0)
                        steps_formatted = "\n".join(
                            f"{i+1}. {step}" for i, step in enumerate(route_calc.get("instructions", []))
                        )
                        stair_note = self._append_stair_priority_note(message)
                        tip_block = f"\n\n{stair_note}" if stair_note else ""
                        reply_text = (
                            f"{conversational_intro}"
                            f"🚶‍♂️ **Walking Directions to {dest_name} ({dest_bld}, Level {dest_flr}) "
                            f"from {orig_name} ({orig_bld}, Level {orig_flr}) ({dist}m):**\n\n"
                            f"{steps_formatted}{tip_block}\n\n"
                            f"Feel free to ask if you need directions to anywhere else!"
                        )
                        handoff = {
                            "type": "NAVIGATION",
                            "start_id": orig_id,
                            "start_name": orig_name,
                            "destination_id": dest_id,
                            "destination_name": dest_name,
                            "route": route_calc,
                        }
                    else:
                        reply_text = (
                            f"📍 Route from **{orig_name}** to **{dest_name}** is currently unavailable."
                        )
                        handoff = {
                            "type": "NAVIGATION_UNAVAILABLE",
                            "start_id": orig_id,
                            "destination_id": dest_id,
                            "error": route_calc.get("error", "Route could not be calculated"),
                        }

                self._record_nlp_turn(session_id, message, reply_text, {
                    "destination": dest_name,
                    "category": dest_match.get("category"),
                    "building": dest_bld
                })

                return {
                    "reply": reply_text,
                    "intent": "GUIDANCE_REQUEST",
                    "destination_id": dest_id,
                    "confidence": 1.0,
                    "entities": {
                        "destination": dest_name,
                        "category": dest_match.get("category"),
                        "building": dest_bld,
                    },
                    "handoff": handoff,
                    "route_info": route_calc,
                    "recommendations": None,
                    "session_id": session_id,
                    "error": None,
                }

            # Case 2: Starting point found, but destination DOES NOT exist in FTMK (e.g. 'kernal')
            elif orig_match and not dest_match:
                orig_name = orig_match["name"]
                orig_bld = orig_match.get("building", "FTMK")
                orig_flr = orig_match.get("floor", 1)
                reply_text = (
                    f"📍 I recognized your starting location as {orig_name} ({orig_bld}, Level {orig_flr}), "
                    f"but '{dest_cand}' was not found in FAIX.\n\n"
                    f"FAIX consists of 5 main blocks (A, B, C, D, E) across Levels 1 to 4. "
                    f"Please verify the destination room name or tell me what facility you are looking for!"
                )
                self._record_nlp_turn(session_id, message, reply_text)
                return {
                    "reply": reply_text,
                    "intent": "LOCATION_QUERY",
                    "destination_id": None,
                    "confidence": 1.0,
                    "entities": {"destination": dest_cand, "category": None, "building": None},
                    "handoff": None,
                    "route_info": None,
                    "recommendations": None,
                    "session_id": session_id,
                    "error": None,
                }

            # Case 3: Destination found, but starting point DOES NOT exist in FTMK
            elif not orig_match and dest_match:
                dest_name = dest_match["name"]
                dest_bld = dest_match.get("building", "FTMK")
                dest_flr = dest_match.get("floor", 1)
                reply_text = (
                    f"📍 I recognized your destination as **{dest_name}** ({dest_bld}, Level {dest_flr}), "
                    f"but starting location **'{orig_cand}'** was not recognized in FTMK.\n\n"
                    f"Would you like walking directions starting from the **Main Entrance** instead?"
                )
                session_mem["last_destination"] = dest_match
                session_mem["direction_destination"] = dest_match
                session_mem["awaiting_direction_confirmation"] = True
                self._record_nlp_turn(session_id, message, reply_text)
                return {
                    "reply": reply_text,
                    "intent": "LOCATION_QUERY",
                    "destination_id": dest_match["id"],
                    "confidence": 1.0,
                    "entities": {"destination": dest_name, "category": dest_match.get("category"), "building": dest_bld},
                    "handoff": None,
                    "route_info": None,
                    "recommendations": None,
                    "session_id": session_id,
                    "error": None,
                }

        # Step 0.2: Check for Non-Existent Facilities or Invalid Room Numbers (e.g. AI Lab 6, BK 8, ATM, etc.)
        non_exist = self._check_non_existent_facility(message)
        if non_exist:
            self._record_nlp_turn(session_id, message, non_exist["reply"])
            return {
                "reply": non_exist["reply"],
                "intent": non_exist.get("intent", "LOCATION_QUERY"),
                "destination_id": non_exist.get("destination_id"),
                "confidence": 1.0,
                "entities": {"destination": None, "category": None, "building": None},
                "handoff": None,
                "route_info": None,
                "recommendations": None,
                "session_id": session_id,
                "error": None,
            }

        # Step 0.25: Check for Faculty / Campus Overview ("what have in ftmk", "in ftmk what facilitity haver", "can you give information about ftmk")
        overview_reply = self._handle_faculty_overview(message)
        if overview_reply:
            self._record_nlp_turn(session_id, message, overview_reply)
            return {
                "reply": overview_reply,
                "intent": "FACILITY_INFO",
                "destination_id": None,
                "confidence": 1.0,
                "entities": {"destination": None, "category": "faculty_overview", "building": None},
                "handoff": None,
                "route_info": None,
                "recommendations": None,
                "session_id": session_id,
                "error": None,
            }

        # Step 0.28: Check for Floor / Level queries ("what is on level 2", "what's in block b level 1", "apa ada kat tingkat 3")
        floor_res = self._handle_floor_level_query(message, session_mem)
        if floor_res:
            self._record_nlp_turn(session_id, message, floor_res["reply"], floor_res.get("entities"))
            floor_res["session_id"] = session_id
            return floor_res

        # Step 0.29: Check for Nearest-Toilet / Anchor-Relative Toilet Queries ("find near toilet in ai lab", "toilet near ai lab 2")
        nearest_res = self._handle_nearest_facility_query(message, session_mem, current_loc)
        if nearest_res:
            self._record_nlp_turn(session_id, message, nearest_res["reply"], nearest_res.get("entities"))
            nearest_res["session_id"] = session_id
            return nearest_res

        # Step 0.3: Check for Pairwise Proximity Comparison ("kernel room near with bk1?", "is ai lab 1 near bk1?")
        prox_res = self._handle_proximity_comparison(message, session_mem)
        if prox_res:
            self._record_nlp_turn(session_id, message, prox_res["reply"], prox_res.get("entities"))
            prox_res["session_id"] = session_id
            return prox_res

        # Step 0.32: Check for Walking Distance & Estimated Travel Time ("how far is it?", "how long does it take?", "berapa jauh?")
        dist_res = self._handle_distance_time_query(message, session_mem, current_loc)
        if dist_res:
            self._record_nlp_turn(session_id, message, dist_res["reply"], dist_res.get("entities"))
            dist_res["session_id"] = session_id
            return dist_res

        # Step 0.35: Check for Surrounding / Nearby Queries ("what surround ai 1", "what is near X", etc.)
        surround_res = self._handle_surrounding_query(message, session_mem)
        if surround_res:
            self._record_nlp_turn(session_id, message, surround_res["reply"], surround_res.get("entities"))
            surround_res["session_id"] = session_id
            return surround_res

        # Step 0.38: Check for Ordinal Selection from previous options ("take me to the first one", "the second one", "number 1")
        ordinal_res = self._handle_ordinal_selection(message, session_mem, current_loc)
        if ordinal_res:
            ordinal_res["session_id"] = session_id
            self._record_nlp_turn(session_id, message, ordinal_res["reply"], ordinal_res.get("entities"))
            return ordinal_res

        # Step 0.4: Check for Conversational / Small-talk queries ("who are you", "thank you", "wifi", etc.)
        conv_res = self._handle_conversational_questions(message)
        if conv_res:
            self._record_nlp_turn(session_id, message, conv_res["reply"])
            return {
                "reply": conv_res["reply"],
                "intent": conv_res.get("intent", "GENERAL_HELP"),
                "destination_id": conv_res.get("destination_id"),
                "confidence": 1.0,
                "entities": {"destination": None, "category": None, "building": None},
                "handoff": None,
                "route_info": None,
                "recommendations": None,
                "session_id": session_id,
                "error": None,
            }

        # Step 0.5: Check for Affirmative Confirmation or Follow-up Navigation Command (including custom origin e.g. "yes from ai lab3")
        is_aff = self._is_affirmative(message)
        is_nav = self._is_navigation_command(message)

        # Check if the user specified an explicit starting point in this turn:
        # e.g. "yes from ai lab3", "from ai lab 3", "yes start from bk 1", "dari bilik viva"
        origin_from_match = re.search(
            r'\b(?:from|dari|dr|starting\s+from|start\s+from)\s+(.+)', message, re.IGNORECASE
        )
        custom_origin_loc = None
        if origin_from_match:
            raw_orig_text = origin_from_match.group(1).strip().rstrip("?.!,")
            if not re.search(r'\b(?:to|ke|towards)\b', raw_orig_text, re.I):
                custom_origin_loc = self._find_location_in_text(raw_orig_text)
                if not custom_origin_loc:
                    # User specified an origin that does not exist in FTMK!
                    target_dest = session_mem.get("direction_destination") or session_mem.get("last_destination")
                    dest_str = f" to **{target_dest['name']}**" if target_dest else ""
                    reply_text = (
                        f"📍 I would be happy to guide you{dest_str}, but starting location "
                        f"**'{raw_orig_text}'** was not recognized in FTMK.\n\n"
                        f"Would you like walking directions starting from the **Main Entrance** instead?"
                    )
                    self._record_nlp_turn(session_id, message, reply_text)
                    return {
                        "reply": reply_text,
                        "intent": "LOCATION_QUERY",
                        "destination_id": target_dest["id"] if target_dest else None,
                        "confidence": 1.0,
                        "entities": {"destination": target_dest["name"] if target_dest else None, "category": None, "building": None},
                        "handoff": None,
                        "route_info": None,
                        "recommendations": None,
                        "session_id": session_id,
                        "error": None,
                    }

        # Check if user specified a destination directly in text WITHOUT "from"
        direct_loc_check = None
        if not origin_from_match:
            direct_loc_check = self._find_location_in_text(message)

        # Did the user say "can you bring me" / "bring me" with NO location, and NO previous destination in memory?
        if is_nav and not direct_loc_check and not custom_origin_loc and not session_mem.get("last_destination") and not session_mem.get("direction_destination"):
            reply_text = (
                "I'd be glad to guide you! Where would you like to go? "
                "You can ask for any room, lab, or area in FAIX (such as C-ACT, AI Lab 1, or the food vendors at the lobby)."
            )
            self._record_nlp_turn(session_id, message, reply_text)
            return {
                "reply": reply_text,
                "intent": "GENERAL_HELP",
                "destination_id": None,
                "confidence": 1.0,
                "entities": {"destination": None, "category": None, "building": None},
                "handoff": None,
                "route_info": None,
                "recommendations": None,
                "session_id": session_id,
                "error": None,
            }

        # Confirmation / Follow-up direction trigger:
        is_confirmation_turn = session_mem.get("awaiting_direction_confirmation", False)

        # Case 1: Affirmative confirmation to an active direction offer ("yes", "sure", "yaa", "yeahh", "ok", "yes from ai lab3")
        if (is_aff or custom_origin_loc) and is_confirmation_turn:
            target_dest = direct_loc_check or session_mem.get("direction_destination") or session_mem.get("last_destination")
            if not target_dest and session_mem.get("last_topic") == "library":
                target_dest = self.repository.get("C-ACT") or self.repository.search_by_name("C-ACT")

            if target_dest:
                session_mem["awaiting_direction_confirmation"] = False
                session_mem["direction_destination"] = None
                session_mem["last_destination"] = target_dest
                session_mem["last_building"] = target_dest.get("building")
                session_mem["last_topic"] = target_dest.get("category")

                # Determine starting origin:
                route_origin_id = current_loc
                if custom_origin_loc:
                    route_origin_id = custom_origin_loc["id"]
                elif session_mem.get("direction_origin") and is_aff:
                    route_origin_id = session_mem["direction_origin"]["id"]
                    session_mem["direction_origin"] = None

                extra_tip = None
                if target_dest.get("id") == "MAIN_ENTRANCE" or session_mem.get("last_topic") == "food":
                    extra_tip = "Once you arrive at the lobby on Level 1, the food vendors (selling Nasi Lemak, Karipap, Pau, snacks & drinks) are set up right near the entrance!"
                extra_tip = self._append_stair_priority_note(message, extra_tip)

                res = self._build_walking_directions_response(route_origin_id, target_dest, extra_tip)
                res["session_id"] = session_id
                self._record_nlp_turn(session_id, message, res["reply"], res["entities"])
                return res

        # Case 2: Explicit navigation command ("bring me to X", "guide me to X", "take me there")
        if is_nav:
            target_dest = direct_loc_check or custom_origin_loc or session_mem.get("direction_destination") or session_mem.get("last_destination")
            if target_dest:
                session_mem["awaiting_direction_confirmation"] = False
                session_mem["direction_destination"] = None
                session_mem["last_destination"] = target_dest
                session_mem["last_building"] = target_dest.get("building")
                session_mem["last_topic"] = target_dest.get("category")

                route_origin_id = current_loc
                if custom_origin_loc:
                    route_origin_id = custom_origin_loc["id"]
                elif session_mem.get("direction_origin"):
                    route_origin_id = session_mem["direction_origin"]["id"]
                    session_mem["direction_origin"] = None

                extra_tip = None
                if target_dest.get("id") == "MAIN_ENTRANCE" or session_mem.get("last_topic") == "food":
                    extra_tip = "Once you arrive at the lobby on Level 1, the food vendors (selling Nasi Lemak, Karipap, Pau, snacks & drinks) are set up right near the entrance!"
                extra_tip = self._append_stair_priority_note(message, extra_tip)

                res = self._build_walking_directions_response(route_origin_id, target_dest, extra_tip)
                res["session_id"] = session_id
                self._record_nlp_turn(session_id, message, res["reply"], res["entities"])
                return res

        # Case 3: User said an affirmation ("sure", "ok", "yes", "yaa") but we were NOT waiting for a direction confirmation!
        # The user was just acknowledging a general remark (e.g. agreeing to check clock/calendar, or saying thanks/ok).
        # Do NOT trigger old walking directions!
        if is_aff and not is_confirmation_turn:
            reply_text = (
                "Glad I could help! 😊 Let me know if you would like to find any room, lab, or need walking directions anywhere in FTMK."
            )
            self._record_nlp_turn(session_id, message, reply_text)
            return {
                "reply": reply_text,
                "intent": "GENERAL_HELP",
                "destination_id": None,
                "confidence": 1.0,
                "entities": {"destination": None, "category": None, "building": None},
                "handoff": None,
                "route_info": None,
                "recommendations": None,
                "session_id": session_id,
                "error": None,
            }

        # User is asking a new question or changing the topic: clear any pending direction confirmation!
        session_mem["awaiting_direction_confirmation"] = False
        session_mem["direction_destination"] = None

        # Step 1: Pre-check for Block inquiries ("which block", "what is in block B", etc.)
        block_reply = self._handle_block_query(message, session_mem, current_loc)
        if block_reply:
            entities = {
                "destination": session_mem.get("last_destination", {}).get("name") if session_mem.get("last_destination") else None,
                "category": "building",
                "building": session_mem.get("last_destination", {}).get("building") if session_mem.get("last_destination") else None,
            }
            self._record_nlp_turn(session_id, message, block_reply, entities)
            return {
                "reply": block_reply,
                "intent": "LOCATION_QUERY",
                "destination_id": session_mem.get("last_destination", {}).get("id") if session_mem.get("last_destination") else None,
                "confidence": 1.0,
                "entities": entities,
                "handoff": None,
                "route_info": None,
                "recommendations": None,
                "session_id": session_id,
                "error": None,
            }

        # Step 2: Pre-check for Special Facilities & Multi-turn (Library, Food/Cafe, Opening Hours)
        special_reply = self._handle_special_facilities(message, session_mem, current_loc)
        if special_reply:
            entities = {
                "destination": session_mem.get("last_destination", {}).get("name") if session_mem.get("last_destination") else None,
                "category": session_mem.get("last_topic"),
                "building": session_mem.get("last_destination", {}).get("building") if session_mem.get("last_destination") else None,
            }
            self._record_nlp_turn(session_id, message, special_reply, entities)
            return {
                "reply": special_reply,
                "intent": "OPENING_HOURS" if (session_mem.get("last_topic") == "hours" or "Opening Hours" in special_reply or "Operating Hours" in special_reply) else "FACILITY_INFO",
                "destination_id": session_mem.get("last_destination", {}).get("id") if session_mem.get("last_destination") else None,
                "confidence": 1.0,
                "entities": entities,
                "handoff": None,
                "route_info": None,
                "recommendations": None,
                "session_id": session_id,
                "error": None,
            }

        # Step 3: Reuse direct location lookup if already computed, otherwise scan text
        direct_loc_match = direct_loc_check if not origin_from_match else self._find_location_in_text(message)

        msg_lower = message.lower()
        # Use strict word boundaries for pronouns so "it" never matches inside "write", "capital", "security", etc.
        has_pronoun = bool(re.search(r'\b(it|there|that place|situ|sana|tempat tu)\b', msg_lower))
        has_campus_reference_intent = bool(re.search(
            r'\b(where|location|directions?|walk|route|path|go|get|bring|take|guide|open|hours|far|long|block|level|floor|kat mana|di mana|jalan|buka|jauh)\b',
            msg_lower
        ))

        # Guard against general/conceptual topic questions ("explain what a database index is",
        # "what is artificial intelligence", "write a python function") without explicit campus cues
        # accidentally matching a room alias or campus recommendation/reference fast-path.
        has_explicit_campus_cue = bool(re.search(
            r'\b(faix|ftmk|utem|block\s*[a-e]|level\s*\d|floor\s*\d|room|rooms|lab\s*\d|labs?|makmal|bilik|'
            r'hall|dewan|office|pejabat|center|centre|studio|theatre|theater|arena|c-act|cact|bk\s*\d|'
            r'surau|toilet|tandas|restroom|lobby|entrance|cafeteria|cafe|parking|wifi|wi-fi|'
            r'place|places|spot|spots|eat|food|library|books|prayer|pray|meal|opening\s+hours|'
            r'printing\s+service|where\s+(?:can\s+i|to)\s+print|photostat|fotostat|cetak|'
            r'directions?|where\s+is|where\s+are|kat\s+man[ae]|di\s+mana|near(?:est)?|campus)\b',
            msg_lower,
        ))
        is_general_topic_question = (not has_explicit_campus_cue) and bool(re.search(
            r'\b(?:explain|what\s+is(?:\s+(?:a|an|the))?|what\'?s\s+(?:a|an|the)|what\s+are|define|'
            r'tell\s+me\s+about|how\s+does\b.*\bwork|how\s+do\s+i\s+(?:write|code|learn|solve|calculate|study|print)|'
            r'how\s+to\s+(?:learn|code|write|solve|program|study|print)|where\s+can\s+i\s+learn|why\s+is|'
            r'write\s+(?:a|an|me)\s+(?:python|java|c\+\+|js|sql|code|function|script|query|essay|email|poem|story)|'
            r'tell\s+me\s+a\s+joke|solve\s+this|calculate|difference\s+between)\b',
            msg_lower.strip()
        ))
        if is_general_topic_question:
            direct_loc_match = None
            has_campus_reference_intent = False

        resolved_fast_loc = direct_loc_match
        if not resolved_fast_loc and has_pronoun and has_campus_reference_intent and session_mem.get("last_destination"):
            resolved_fast_loc = session_mem["last_destination"]

        is_explicit_location_inquiry = (not is_general_topic_question) and any(re.search(p, msg_lower) for p in [
            r'\bwhere\b', r'\bkat\s+man[ae]\b', r'\bdi\s+mana\b', r'\blocation\s+of\b',
            r'\binfo\s+about\b', r'\bapa\s+ada\s+kat\b'
        ]) and not self._is_navigation_command(message) and not any(kw in msg_lower for kw in [
            "walking directions", "directions to", "how to get to", "how do i get to", "how can i get to",
            "take me to", "bring me to", "lead me to", "route to", "jalan ke"
        ])

        is_guidance_fast = (not is_general_topic_question) and (
            self._is_navigation_command(message)
            or any(kw in msg_lower for kw in [
                "walking directions", "directions to", "how to get to", "how do i get to", "how can i get to",
                "take me to", "bring me to", "guide me to", "lead me to", "route to", "nearest path",
                "shortest path", "fastest way", "jalan ke", "nak ke", "bawa saya ke"
            ])
        )
        # Campus recommendation context requires a physical campus/facility/activity cue
        # (not bare tech domain words like "database", "ai", "software", "network", "robotics").
        has_physical_campus_rec_cue = bool(re.search(
            r'\b(room|rooms|lab|labs|place|places|spot|spots|study|eat|food|print|pray|meeting|group|quiet|'
            r'faix|ftmk|utem|campus|block|toilet|tandas|surau|bilik|makmal|tempat|chill|relax|seat|seats|desk|wifi|parking|coffee|drink|lunch|breakfast)\b',
            msg_lower
        ))
        has_tech_campus_rec_cue = bool(re.search(
            r'\b(pc|computer|ai|robotics|gaming|multimedia|network|cybersecurity|hardware|vr|software|database)\b',
            msg_lower
        )) and bool(re.search(r'\b(room|rooms|lab|labs|place|places|spot|spots|bilik|makmal|faix|ftmk|utem|campus|here|use|access)\b', msg_lower))
        has_campus_rec_context = (not is_general_topic_question) and (has_physical_campus_rec_cue or has_tech_campus_rec_cue)
        is_rec_fast = has_campus_rec_context and any(kw in msg_lower for kw in ["recommend", "cadang", "where can i", "suggest"])

        # Fast-path deterministic campus queries without blocking on Ollama LLM
        skip_llm = False
        used_general_chat = False
        if resolved_fast_loc and (is_guidance_fast or is_explicit_location_inquiry or has_campus_reference_intent or len(message.split()) <= 8):
            skip_llm = True
            intent = "GUIDANCE_REQUEST" if is_guidance_fast else "LOCATION_QUERY"
            entities = {
                "destination": resolved_fast_loc["name"],
                "category": resolved_fast_loc.get("category"),
                "building": resolved_fast_loc.get("building"),
            }
            raw_dest = resolved_fast_loc["name"]
            category = resolved_fast_loc.get("category")
            building = resolved_fast_loc.get("building")
            reply = None
        elif is_rec_fast and self.recommendation_engine is not None:
            skip_llm = True
            intent = "DESTINATION_RECOMMENDATION"
            entities = {
                "destination": resolved_fast_loc["name"] if resolved_fast_loc else None,
                "category": resolved_fast_loc.get("category") if resolved_fast_loc else None,
                "building": resolved_fast_loc.get("building") if resolved_fast_loc else None,
            }
            raw_dest = entities["destination"]
            category = entities["category"]
            building = entities["building"]
            reply = None

        # Step 4: Run Ollama NLP processing
        # - General questions (no campus room/nav intent) use natural plain-text Gen AI chat_general()
        # - Ambiguous campus-like queries use structured JSON NLPModule.process()
        if not skip_llm:
            try:
                nlp = await asyncio.to_thread(self.get_or_create_session, session_id)
                is_location_or_facility_inquiry = is_explicit_location_inquiry or any(
                    re.search(p, msg_lower) for p in [
                        r'\bdo\s+you\s+have\b',
                        r'\bis\s+there\s+(?:a|an|any)\b',
                        r'\bare\s+there\s+any\b',
                        r'\bfind\s+.+\b(?:room|lab|makmal|bilik|hall|office)\b',
                    ]
                )
                if not direct_loc_match and not is_guidance_fast and not is_rec_fast and not has_campus_reference_intent and not is_location_or_facility_inquiry:
                    used_general_chat = True
                    gen_reply = await asyncio.to_thread(nlp.chat_general, message)
                    intent = "GENERAL_HELP"
                    entities = {"destination": None, "category": None, "building": None}
                    raw_dest = None
                    category = None
                    building = None
                    reply = gen_reply if (gen_reply and gen_reply.strip()) else None
                else:
                    result = await asyncio.to_thread(nlp.process, message)

                    intent = result.get("intent", "GENERAL_HELP")
                    entities = result.get("entities") or {
                        "destination": None,
                        "category": None,
                        "building": None,
                    }
                    raw_dest = result.get("destination") or entities.get("destination")
                    category = entities.get("category")
                    building = entities.get("building")
                    reply = self._sanitize_reply_language(result.get("reply", "I'm here to help."))

            except Exception as exc:
                print(f"[AssistantService] Ollama error: {exc}")
                intent = "GENERAL_HELP"
                entities = {"destination": None, "category": None, "building": None}
                raw_dest = None
                category = None
                building = None
                reply = None

        # Step 5: Resolve Location (priority: direct text match > raw NLP entity > session memory)
        loc_match = direct_loc_match
        if not loc_match and raw_dest and not used_general_chat:
            loc_match = self.repository.get(raw_dest)
            if not loc_match:
                loc_match = self.repository.search_by_name(raw_dest)
            if not loc_match:
                matches = self.repository.search(raw_dest)
                if matches:
                    loc_match = matches[0]

        # Multi-turn reference resolution: only when query actually refers to a campus location/navigation
        if not loc_match and has_pronoun and has_campus_reference_intent and not used_general_chat and session_mem.get("last_destination"):
            loc_match = session_mem["last_destination"]

        # Dynamic nearest toilet resolution: only pick closest when user did NOT specify a block/level toilet
        if (not loc_match or loc_match.get("category") != "toilet") and re.search(r'\b(toilet|toilets|restroom|restrooms|tandas|washroom|washrooms|wc)\b', msg_lower):
            if loc_match and loc_match.get("category") != "toilet" and not orig_match:
                orig_match = loc_match
            nearest_origin_id = (orig_match["id"] if orig_match else None) or (session_mem.get("direction_origin") or {}).get("id") or current_loc
            nearest_t, _, _ = self._find_nearest_facility(nearest_origin_id, "toilet")
            if nearest_t:
                loc_match = nearest_t

        # Update session memory if destination resolved
        if loc_match:
            session_mem["last_destination"] = loc_match
            session_mem["last_building"] = loc_match.get("building")
            session_mem["last_topic"] = loc_match.get("category")
            destination_id = loc_match["id"]
        else:
            destination_id = None

        destination_name = loc_match["name"] if loc_match else (raw_dest or "your destination")

        # Step 6: Check if query is asking for guidance / directions
        # Note: Pure location inquiries ("where is", "where the", "location of", "kat mana") are NOT immediate route calculations.
        # They will be answered in Step 9 by explaining the room location and asking: "Do you want to show a direction walking?"
        is_explicit_location_inquiry = any(re.search(p, msg_lower) for p in [
            r'\bwhere\b', r'\bkat\s+man[ae]\b', r'\bdi\s+mana\b', r'\blocation\s+of\b',
            r'\btell\s+me\s+about\b', r'\binfo\s+about\b', r'\bapa\s+ada\s+kat\b'
        ]) and not self._is_navigation_command(message) and not any(kw in msg_lower for kw in [
            "walking directions", "directions to", "how to get to", "how do i get to", "how can i get to",
            "take me to", "bring me to", "lead me to", "route to", "jalan ke"
        ])

        is_guidance_query = (
            (intent == "GUIDANCE_REQUEST" and not is_explicit_location_inquiry)
            or self._is_navigation_command(message)
            or any(kw in msg_lower for kw in [
                "walking directions", "directions to", "how to get to", "how do i get to", "how can i get to",
                "take me to", "bring me to", "guide me to", "lead me to", "route to", "nearest path",
                "shortest path", "fastest way", "jalan ke", "nak ke", "bawa saya ke"
            ])
        )

        route_info = None
        recommendations_list = None
        handoff = None

        # Step 7: Route calculation for GUIDANCE_REQUEST
        if is_guidance_query and destination_id:
            intent = "GUIDANCE_REQUEST"
            extra_tip = None
            if destination_id == "MAIN_ENTRANCE" or session_mem.get("last_topic") == "food":
                extra_tip = "Once you arrive at the lobby on Level 1, the food vendors (selling Nasi Lemak, Karipap, Pau, snacks & drinks) are set up right near the entrance!"
            extra_tip = self._append_stair_priority_note(message, extra_tip)

            start_origin_id = (orig_match["id"] if orig_match else None) or (session_mem.get("direction_origin") or {}).get("id") or current_loc
            dir_res = self._build_walking_directions_response(start_origin_id, loc_match, extra_tip)
            route_info = dir_res["route_info"]
            handoff = dir_res["handoff"]
            session_mem["awaiting_direction_confirmation"] = False

            # Intelligently blend Ollama's conversational opening with the verified walking route
            if reply and reply.strip() and not reply.startswith("🚶‍♂️"):
                clean_ollama = re.sub(
                    r'(?:Would you like|Do you want|Shall I|Would you need).*?(?:directions?|walk|guide).*?\??',
                    'Here are your walking directions:',
                    reply,
                    flags=re.IGNORECASE
                ).strip()
                if not clean_ollama.endswith(":") and not clean_ollama.endswith("."):
                    clean_ollama += ":"
                reply = f"{clean_ollama}\n\n{dir_res['reply']}"
            else:
                reply = dir_res["reply"]

        # Step 8: Handle DESTINATION_RECOMMENDATION (only for campus/facility recommendation requests)
        elif intent == "DESTINATION_RECOMMENDATION" or (has_campus_rec_context and any(kw in msg_lower for kw in ["recommend", "cadang", "where can i", "suggest"])):
            if self.recommendation_engine:
                rec_result = self.recommendation_engine.recommend(
                    query=message,
                    category=category,
                    destination=destination_name if loc_match else raw_dest,
                    building=building,
                )
                recommendations_list = rec_result.get("recommendations", [])
                top_match = rec_result.get("top_match")

                if top_match:
                    destination_id = top_match["destination_id"]
                    matched_obj = self.repository.get(destination_id)
                    if matched_obj:
                        session_mem["last_destination"] = matched_obj
                        session_mem["last_building"] = matched_obj.get("building")

                handoff = {
                    "type": "RECOMMENDATION",
                    "top_match": top_match,
                    "total_found": rec_result.get("total_found", 0),
                    "recommendations": recommendations_list,
                }

                if recommendations_list:
                    rec_objs = []
                    for r in recommendations_list:
                        obj = self.repository.get(r.get("destination_id")) or self.repository.search_by_name(r.get("name", ""))
                        if obj:
                            rec_objs.append(obj)
                    if rec_objs:
                        session_mem["last_options_list"] = rec_objs

                    recs_text = "\n".join(
                        f"• **{r['name']}** — {r.get('building', '')}, Level {r.get('floor', '')}"
                        for r in recommendations_list[:4]
                    )
                    reply = (
                        f"💡 **Recommended destinations for your request:**\n\n"
                        f"{recs_text}\n\n"
                        f"Would you like walking directions to the first one, or another specific room?"
                    )

        # Step 9: Handle LOCATION_QUERY / FACILITY_INFO with identified destination
        elif loc_match:
            bld = loc_match.get("building", "FAIX")
            flr = loc_match.get("floor", 1)
            desc = loc_match.get("description", "")
            facs = ", ".join(loc_match.get("facilities", [])) if loc_match.get("facilities") else "standard facilities"
            hours = loc_match.get("opening_hours")
            hours_str = f"Weekdays: {hours.get('weekday', 'N/A')}" if hours else "Regular campus hours (8:00 AM – 6:00 PM)"

            session_mem["last_destination"] = loc_match
            session_mem["direction_destination"] = loc_match
            session_mem["awaiting_direction_confirmation"] = True

            if orig_match:
                session_mem["direction_origin"] = orig_match

            confirm_question = f"Do you want to show a direction walking to **{destination_name}**?"

            # If Ollama already generated an intelligent, personalized explanation, preserve Ollama's voice!
            if reply and reply.strip() and len(reply) > 20 and (destination_name.lower() in reply.lower() or bld.lower() in reply.lower()):
                clean_reply = re.sub(
                    r'(?i)\s*(?:Would you like|Do you want|Shall I|Would you need|Do you need)\b[^\.\?\n]*(?:direction|walk|guide|way|path|route)[^\.\?\n]*(?:\?|\.|$)',
                    '',
                    reply
                ).strip()
                clean_reply = re.sub(r'\n\s*🚶.*', '', clean_reply, flags=re.DOTALL).strip()
                reply = f"{clean_reply}\n\n📍 **Location:** {bld}, Level {flr}\n{confirm_question}"
            else:
                desc_line = f"• **Description:** {desc}\n" if desc else ""
                reply = (
                    f"📍 **{destination_name}** is located in **{bld}, Level {flr}**.\n\n"
                    f"{desc_line}"
                    f"• **Facilities:** {facs}\n"
                    f"• **Hours:** {hours_str}\n\n"
                    f"{confirm_question}"
                )
            handoff = {
                "type": "LOCATION_INFO",
                "location": loc_match,
            }

        # Step 9.5: Safeguard for location queries that did not match any place in FAIX
        elif not loc_match and not used_general_chat and (
            intent == "LOCATION_QUERY"
            or (is_explicit_location_inquiry and has_campus_reference_intent)
            or any(re.search(p, msg_lower) for p in [
                r'\bwhere\s+(?:is|are|the)\b',
                r'\blocation\s+of\b',
                r'\bkat\s+man[ae]\b',
                r'\bdi\s+mana\b',
                r'\bapa\s+ada\s+kat\b',
                r'\bdo\s+you\s+have\b',
                r'\bis\s+there\s+(?:a|an|any)\b',
                r'\bare\s+there\s+any\b',
                r'\bfind\s+.+\b(?:room|lab|makmal|bilik|hall|office)\b',
            ])
        ):
            query_target = raw_dest or re.sub(
                r'\b(where\s+is|where\s+are|where\s+the|where|location\s+of|kat\s+mana|kat\s+mane|mana|di\s+mana|apa\s+ada\s+kat|do\s+you\s+have|is\s+there\s+(?:a|an|any)|are\s+there\s+any|how\s+to\s+get\s+to|how\s+do\s+i\s+get\s+to|find|cari|show\s+me|tell\s+me\s+about|tell\s+me|info\s+about|the|a|an)\b',
                '',
                msg_lower,
            )
            query_target = re.sub(r'[?!.,]+', '', query_target).strip()
            query_target = re.sub(r'\s+', ' ', query_target).strip()
            if query_target and len(query_target) >= 2:
                intent = "LOCATION_QUERY"
                related_rooms = self._suggest_related_rooms(query_target, limit=3)
                if related_rooms:
                    session_mem["last_options_list"] = related_rooms
                    rooms_text = "\n".join(
                        f"• **{r['name']}** — {r.get('building', 'FAIX')}, Level {r.get('floor', '')}"
                        for r in related_rooms
                    )
                    reply = (
                        f"We don't have '{query_target}' at FAIX, but I found rooms that relate to your request:\n"
                        f"{rooms_text}\n\n"
                        f"Would you like walking directions to one of these?"
                    )
                else:
                    reply = (
                        f"We don't have '{query_target}' at FAIX. FAIX has 5 connected blocks (Blocks A–E, Levels 1–4) "
                        f"with lecture rooms (BK 1–7, 13–16), AI & Computing Labs, C-ACT, and admin offices. "
                        f"Tell me what you're looking for (like a lab, study spot, or office) and I'll point you the right way!"
                    )

        # Step 10: Default / Arithmetic & Joke Fallback if LLM was offline or returned empty
        if not reply or not reply.strip():
            math_match = re.search(
                r'^\s*(?:what(?:\s+is|\s+it\'?s|\'?s)?\s+|calculate\s+|solve\s+)?(\d+(?:\.\d+)?)\s*([\+\-\*\/])\s*(\d+(?:\.\d+)?)\s*\??$',
                msg_lower,
            )
            if math_match:
                n1 = float(math_match.group(1))
                op = math_match.group(2)
                n2 = float(math_match.group(3))
                ans = {"+": n1 + n2, "-": n1 - n2, "*": n1 * n2, "/": (n1 / n2 if n2 != 0 else "undefined (division by zero)")}.get(op)
                if isinstance(ans, float) and ans.is_integer():
                    ans = int(ans)
                reply = f"The answer to {math_match.group(1)} {op} {math_match.group(3)} is {ans}."
                intent = "GENERAL_HELP"
            elif any(w in msg_lower for w in ["joke", "lawak", "kelakar"]):
                reply = "Why do programmers prefer dark mode? Because light attracts bugs! 😄"
                intent = "GENERAL_HELP"
            else:
                reply = (
                    "Sorry, I'm a guidance robot at FAIX (UTeM), and I can't answer that right now. "
                    "However, I'd be happy to help you find rooms, labs, offices, food, or give step-by-step walking directions around Blocks A to E! "
                    "Where would you like to go?"
                )

        session_mem["last_intent"] = intent

        # Strip noisy raw Markdown asterisks/hashes so mobile UI and API outputs stay clean
        if reply:
            reply = re.sub(r'^\s{0,3}#{1,4}\s+', '', reply, flags=re.MULTILINE)
            reply = re.sub(r'\*\*(.+?)\*\*', r'\1', reply)
            reply = re.sub(r'(?<!\S)\*([^*\n]+?)\*(?!\S)', r'\1', reply)
            reply = reply.replace("**", "")

        final_entities = {
            "destination": destination_name if loc_match else raw_dest,
            "category": category or (loc_match.get("category") if loc_match else None),
            "building": building or (loc_match.get("building") if loc_match else None),
        }
        if skip_llm and reply:
            self._record_nlp_turn(session_id, message, reply, final_entities)

        return {
            "reply": reply,
            "intent": intent,
            "destination_id": destination_id,
            "confidence": 1.0,
            "entities": final_entities,
            "handoff": handoff,
            "route_info": route_info,
            "recommendations": recommendations_list,
            "session_id": session_id,
            "error": None,
        }


# Singleton instance for easy dependency injection
assistant_service = AssistantService()
