"""
Campus NLP Engine
=================
Deterministic, high-performance Natural Language Processing module for campus navigation.
Handles:
1. Spelling correction & typo fixing (e.g. 'short part' -> 'short path', 'toliet' -> 'toilet')
2. Stemming, plural/singular normalization & room abbreviations
3. Longest-alias-first campus entity resolution (prevents substring collision bugs)
4. Flexible Origin-to-Destination semantic slot extraction
"""

import difflib
import json
import re
from pathlib import Path
from typing import Optional, Dict, Any, Tuple, List, Set


class CampusNLP:
    """Production NLP preprocessor and entity resolution engine."""

    # Common navigation, intent, and campus typos
    TYPO_CORRECTIONS = {
        # Navigation / path typos
        r'\bshort\s+part\b': 'short path',
        r'\bshot\s+path\b': 'short path',
        r'\bshrot\s+path\b': 'short path',
        r'\bsort\s+path\b': 'short path',
        r'\bfastes\b': 'fastest',
        r'\bquickes\b': 'quickest',
        r'\bdirecsion\b': 'direction',
        r'\bderiction\b': 'direction',
        r'\bdirection\b': 'direction',
        r'\bdirections\b': 'directions',
        r'\bderictions\b': 'directions',
        r'\bdirecsions\b': 'directions',
        r'\bwalkin\b': 'walking',
        r'\bguid\b': 'guide',
        r'\bguidence\b': 'guidance',
        r'\bsurrond\b': 'surround',
        r'\bsuround\b': 'surround',
        r'\bjln\b': 'jalan',
        r'\bfacilitity\b': 'facility',
        r'\bfaciltiy\b': 'facility',
        r'\bhaver\b': 'have',
        r'\bkernal\b': 'kernel',
        r'\binfo\b': 'information',
        r'\bfaculti\b': 'faculty',
        r'\bfakulti\b': 'faculty',
        r'\bnear\s+with\b': 'near',
        r'\bclose\s+with\b': 'close to',
        r'\bsebelah\s+dengan\b': 'sebelah',
        r'\bdekat\s+dengan\b': 'dekat',

        # Facility / amenity typos
        r'\btoliet\b': 'toilet',
        r'\btoilete\b': 'toilet',
        r'\btoliets\b': 'toilets',
        r'\brestrom\b': 'restroom',
        r'\brestroms\b': 'restrooms',
        r'\bwashrom\b': 'washroom',
        r'\blibary\b': 'library',
        r'\blibrari\b': 'library',
        r'\bperpus\b': 'perpustakaan',
        r'\bcafetaria\b': 'cafeteria',
        r'\bmakml\b': 'makmal',
        r'\blabratory\b': 'laboratory',
        r'\blabrotory\b': 'laboratory',

        # Campus room names & spelling errors
        r'\bsysem\b': 'systems',
        r'\bsytem\b': 'systems',
        r'\bsistem\b': 'systems',
        r'\bprogam\b': 'programming',
        r'\bprogrem\b': 'programming',
        r'\bprograming\b': 'programming',
        r'\bmultimeda\b': 'multimedia',
        r'\bsoft\s*eng\b': 'software engineering',
        r'\bsoft\s*ware\b': 'software',
        r'\bdatbase\b': 'database',
        r'\bdatabse\b': 'database',
        r'\bnetwrok\b': 'network',
        r'\blectur\b': 'lecture',
        r'\blecktur\b': 'lecture',
        r'\bseminr\b': 'seminar',
        r'\bmeetin\b': 'meeting',
    }

    # Speech-To-Text (STT) phonetic corrections for acoustic slips
    SPEECH_TO_TEXT_CORRECTIONS = [
        # Class vs Glass acoustic slips (minimal pair: /klæs/ vs /glæs/)
        (r'\bsurrounding\s+glass(?:es)?\b', 'surrounding class'),
        (r'\bglass\s*rooms?\b', 'classroom'),
        (r'\b(?:in|at|near|beside|into)\s+glass(?:es)?\b', 'in class'),
        (r'\bglass\b', 'class'),
        (r'\bglasses\b', 'classes'),
        # Bilik Kuliah / BK acoustic slips
        (r'\bbilly\s*kulia\s*(?:to|too|two)\b', 'bilik kuliah 2'),
        (r'\bbilly\s*kulia\s*(?:tree|free|three)\b', 'bilik kuliah 3'),
        (r'\bbilly\s*kulia\s*(?:tour|for|door|four)\b', 'bilik kuliah 4'),
        (r'\bbilly\s*kulia\s*(?:that|dat)\s*one\b', 'bilik kuliah 1'),
        (r'\bbilly\s*kulia\s*([0-9]{1,2})\b', r'bilik kuliah \1'),
        (r'\bbilly\s*kulia\b', 'bilik kuliah'),
        (r'\bbillie\s*kulia\b', 'bilik kuliah'),
        (r'\bbilly\s*clear\b', 'bilik clear'),
        # Dewan Kuliah / DK acoustic slips
        (r'\b(?:where\s+did\s+europe|where\s+do\s+you\s+and\s+europe)\b', 'where is dewan kuliah'),
        (r'\b(?:the\s+one\s+cool\s+yeah|the\s+one\s+kulia)\b', 'dewan kuliah'),
        (r'\b(?:die\s*k|day\s*k)\b', 'dk'),
        (r'\b(?:bee\s*k|be\s*k)\b', 'bk'),
        # Programming Lab acoustic slips
        (r'\bprogram\s+(?:that|dat)\s*one\b', 'programming lab 1'),
        (r'\bprog(?:ram(?:ming)?)?\s*lab\s+(?:that|dat)\s*one\b', 'programming lab 1'),
        (r'\bprogram\s+that\s+two\b', 'programming lab 2'),
        # AI Lab acoustic slips
        (r'\bai\s+lab\s+(?:tour|for|door)\b', 'ai lab 4'),
        (r'\bai\s+lab\s+(?:to|too)\b', 'ai lab 2'),
        (r'\bai\s+lab\s+(?:tree|free)\b', 'ai lab 3'),
        (r'\bai\s+lab\s+(?:point|won|wan)\b', 'ai lab 1'),
        (r'\b(?:eye|ay)\s+lab\s*([1-4])\b', r'ai lab \1'),
        # Makmal phonetic slips
        (r'\b(?:mac\s*mall|mak\s*mal|muck\s*mall)\b', 'makmal'),
        # Multimedia Lab slips
        (r'\bmulti(?:media)?\s*(?:lab\s*)?(?:tour|for|door)\b', 'multimedia lab 4'),
        (r'\bmulti(?:media)?\s*(?:lab\s*)?(?:to|too)\b', 'multimedia lab 2'),
        (r'\bmulti(?:media)?\s*(?:lab\s*)?(?:tree|free)\b', 'multimedia lab 3'),
        (r'\bmulti(?:media)?\s*(?:lab\s*)?(?:that|dat)\s*one\b', 'multimedia lab 1'),
        # C-ACT slips
        (r'\b(?:see\s*act|sea\s*act|c\s*act)\b', 'c-act'),
    ]

    # Contractions and room abbreviations
    ABBREVIATION_PATTERNS = [
        # Programming Lab (normal + spoken reversed "lab program 1")
        (r'\b(?:makmal\s*(?:program(?:ming)?|pengaturcaraan)|prog(?:ram(?:ming)?)?\s*lab(?:oratory)?|lab\s*(?:program(?:ming)?|pengaturcaraan))\s*([1-4])\b', r'programming lab \1'),
        (r'\b(?:makmal\s*(?:program(?:ming)?|pengaturcaraan)|prog(?:ram(?:ming)?)?\s*lab(?:oratory)?|lab\s*(?:program(?:ming)?|pengaturcaraan))\b(?!\s*[0-9])', 'programming lab 1'),
        # AI Lab (normal + "ai ab 1" + spoken reversed "lab ai 1")
        (r'\b(?:makmal\s*ai|ai\s*(?:lab(?:oratory)?|ab)|lab\s*ai|ai)\s*([1-4])\b', r'ai lab \1'),
        (r'\b(?:makmal\s*ai|ai\s*(?:lab(?:oratory)?|ab)|lab\s*ai)\b(?!\s*[0-9])', 'ai lab 1'),
        # Database Lab
        (r'\b(?:makmal\s*(?:pangkalan\s*data|database)|(?:data(?:base)?|db)\s*lab(?:oratory)?|lab\s*(?:data(?:base)?|db|pangkalan\s*data))\s*([1-3])\b', r'database lab \1'),
        (r'\b(?:makmal\s*(?:pangkalan\s*data|database)|(?:data(?:base)?|db)\s*lab(?:oratory)?|lab\s*(?:data(?:base)?|db|pangkalan\s*data))\b(?!\s*[0-9])', 'database lab 1'),
        # Software Engineering Lab
        (r'\b(?:makmal\s*kejuruteraan\s*perisian|(?:soft(?:ware)?\s*eng(?:ineering)?|se)\s*lab(?:oratory)?|lab\s*(?:soft(?:ware)?\s*eng(?:ineering)?|se))\s*([1-3])\b', r'software engineering lab \1'),
        (r'\b(?:makmal\s*kejuruteraan\s*perisian|(?:soft(?:ware)?\s*eng(?:ineering)?|se)\s*lab(?:oratory)?|lab\s*(?:soft(?:ware)?\s*eng(?:ineering)?|se))\b(?!\s*[0-9])', 'software engineering lab 1'),
        # Multimedia Lab
        (r'\b(?:makmal\s*multimedia|(?:multi(?:media)?|mm)\s*lab(?:oratory)?|lab\s*(?:multi(?:media)?|mm))\s*([1-4])\b', r'multimedia lab \1'),
        (r'\b(?:makmal\s*multimedia|(?:multi(?:media)?|mm)\s*lab(?:oratory)?|lab\s*(?:multi(?:media)?|mm))\b(?!\s*[0-9])', 'multimedia lab 1'),
        # Network Lab
        (r'\b(?:makmal\s*rangkaian|(?:net(?:work)?)\s*lab(?:oratory)?|lab\s*(?:net(?:work)?|rangkaian))\s*([1-2])\b', r'network lab \1'),
        (r'\b(?:makmal\s*rangkaian|(?:net(?:work)?)\s*lab(?:oratory)?|lab\s*(?:net(?:work)?|rangkaian))\b(?!\s*[0-9])', 'network lab 1'),
        # Lecture Rooms (BK 1 - 16)
        (r'\b(?:lec(?:ture)?\s*room|bilik\s*kuliah|bk)\s*([0-9]{1,2})\b', r'lecture room \1'),
        (r'\b(?:lec(?:ture)?\s*room|bilik\s*kuliah)\b(?!\s*[0-9])', 'lecture room 1'),
        (r'\bdewan\s*seminar\b', 'seminar hall'),
        # Audio Recording Room
        (r'\b(?:audio\s*recording|rakaman\s*audio)\s*(?:room)?\s*([1-2])\b', r'audio recording room \1'),
        # Systems Lab vs Systems and Hardware Lab
        (r'\bsystem\s*and\s*hardware\s*(?:lab)?\b', 'systems and hardware lab'),
        (r'\bsystem\s*lab\b', 'systems lab'),
        # Common Facilities
        (r'\brobot(?:ic(?:s)?)?\s*lab\b', 'robotics lab'),
        (r'\bvr\s*lab\b', 'virtual reality lab'),
        (r'\bgames?\s*lab\b', 'computer games lab'),
        (r'\bcommon\s*room\b', "students common room"),
        (r'\bdiscussion\s*room\b', 'discussion room'),
        (r'\bbilik\s+bincang\s+pentadbiran\b', 'administrative discussion room'),
        (r'\bbincang\b(?!\s+pentadbiran)', 'discussion room'),
        (r'\bseminar\s*(?:hall|room)?\b', 'seminar hall'),
        (r'\bexam\s*hall\b', 'seminar hall'),
        (r'\bviva\s*(?:room)?\b', 'viva room'),
        (r'\bmeeting\s*room\b', 'main meeting room'),
        (r'\bcact\b', 'c-act'),
        (r'\b(?:bilik\s+)?clear(?:\s+room)?\b', 'clear room'),
        (r'\b(?:tangga|staircase|stairway)\b', 'stairs'),
        (r'\b(?:musolla|prayer\s*room)\b', 'surau'),
        (r'\b(?:jambatan|jejantas)\b', 'bridge'),
        (r'\b(?:tandas|bilik\s*air|washroom)\b', 'toilet'),
    ]

    # Vocal filler words and hesitation noises (English & Malay)
    FILLER_PATTERNS = [
        r'\b(?:u+h+m*|u+m+|h+m+|e+r+m*|a+h+|e+h+|e+m+|a+a+)\b',
        r'\[(?:music|applause|laughter|silence|sigh|cough|throat-clearing|groan|bell)\]',
        r'\((?:music|applause|laughter|silence|sigh|cough|throat-clearing|groan|bell)\)',
    ]

    # Spoken number conversion (English & Malay -> digits)
    NUMBER_WORD_MAP = [
        (r'\bsebelas\b', '11'),
        (r'\bdua\s*belas\b', '12'),
        (r'\btiga\s*belas\b', '13'),
        (r'\bempat\s*belas\b', '14'),
        (r'\blima\s*belas\b', '15'),
        (r'\benam\s*belas\b', '16'),
        (r'\beleven\b', '11'),
        (r'\btwelve\b', '12'),
        (r'\bthirteen\b', '13'),
        (r'\bfourteen\b', '14'),
        (r'\bfifteen\b', '15'),
        (r'\bsixteen\b', '16'),
        (r'\b(?:zero|sifar|kosong)\b', '0'),
        (r'\b(?:one|first|satu|pertama)\b', '1'),
        (r'\b(?:two|second|dua|kedua)\b', '2'),
        (r'\b(?:three|third|tiga|ketiga)\b', '3'),
        (r'\b(?:four|fourth|empat|keempat)\b', '4'),
        (r'\b(?:five|fifth|lima|kelima)\b', '5'),
        (r'\b(?:six|sixth|enam|keenam)\b', '6'),
        (r'\b(?:seven|seventh|tujuh|ketujuh)\b', '7'),
        (r'\b(?:eight|eighth|lapan|kelapan)\b', '8'),
        (r'\b(?:nine|ninth|sembilan|kesembilan)\b', '9'),
        (r'\b(?:ten|tenth|sepuluh|kesepuluh)\b', '10'),
    ]

    # Stopwords protected from accidental similarity mutation
    STOPWORDS = {
        'what', 'whats', 'what\'s', 'which', 'where', 'wheres', 'who', 'how',
        'does', 'do', 'did', 'is', 'are', 'was', 'were', 'have', 'has', 'had',
        'in', 'at', 'on', 'the', 'a', 'an', 'to', 'for', 'from', 'of', 'with',
        'and', 'or', 'so', 'can', 'could', 'would', 'should', 'will',
        'i', 'me', 'my', 'you', 'your', 'it', 'its', 'there', 'this', 'that'
    }

    # Core campus environment vocabulary base
    STATIC_DOMAIN_VOCABULARY = {
        "class", "classes", "classroom", "classrooms", "lab", "labs", "laboratory",
        "lecture", "hall", "room", "rooms", "programming", "software", "network",
        "database", "multimedia", "robotics", "artificial", "intelligence", "viva",
        "seminar", "surrounding", "building", "level", "floor", "facility", "facilities",
        "corridor", "bridge", "skybridge", "jambatan", "toilet", "restroom", "tandas",
        "surau", "musolla", "prayer", "stair", "stairs", "staircase", "tangga",
        "library", "cafeteria", "office",
        "direction", "directions", "entrance", "block", "path", "shortest", "nearest"
    }

    _cached_domain_vocabulary: Optional[Set[str]] = None
    _cached_vocab_skeletons: Optional[Dict[str, str]] = None
    _cached_alias_patterns: Optional[Tuple[int, List[Tuple[re.Pattern, Dict[str, Any]]]]] = None

    @classmethod
    def phonetic_skeleton(cls, word: str) -> str:
        """
        Acoustic-phonetic consonant skeleton normalizer (Metaphone/Soundex hybrid).
        Normalizes voicing pairs (/k/ vs /g/, /p/ vs /b/, /t/ vs /d/, /f/ vs /v/)
        so acoustic speech slips produce identical phonetic hashes.
        """
        if not word:
            return ""
        w = word.lower().strip()
        w = w.replace('ph', 'f').replace('th', 't').replace('ck', 'k').replace('dg', 'j').replace('wh', 'w')
        charmap = {'c': 'k', 'q': 'k', 'g': 'k', 'p': 'b', 't': 'd', 'v': 'f', 'z': 's', 'j': 'ch', 'y': 'i'}
        res = []
        for i, ch in enumerate(w):
            mapped = charmap.get(ch, ch)
            if i > 0 and mapped in 'aeiou':
                continue
            if not res or res[-1] != mapped:
                res.append(mapped)
        return ''.join(res)

    @classmethod
    def get_domain_vocabulary(cls) -> Tuple[Set[str], Dict[str, str]]:
        """
        Dynamically extracts and caches the full campus vocabulary and phonetic skeletons
        from both static keywords and locations.json (Block A to E).
        """
        if cls._cached_domain_vocabulary is not None and cls._cached_vocab_skeletons is not None:
            return cls._cached_domain_vocabulary, cls._cached_vocab_skeletons

        vocab = set(cls.STATIC_DOMAIN_VOCABULARY)
        try:
            current_dir = Path(__file__).resolve().parent
            repo_root = current_dir.parent
            loc_file = repo_root / "module_1_back_end" / "backend" / "knowledge_base" / "data" / "locations.json"
            if loc_file.exists():
                with open(loc_file, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    locs = data.get("locations", []) if isinstance(data, dict) else data
                    for loc in locs:
                        sources = [
                            loc.get("name", ""),
                            loc.get("category", ""),
                            loc.get("building", ""),
                        ] + loc.get("aliases", []) + loc.get("keywords", [])
                        for s in sources:
                            for token in re.findall(r'[a-zA-Z0-9]+', s.lower()):
                                if len(token) >= 2:
                                    vocab.add(token)
        except Exception:
            pass

        skeletons = {w: cls.phonetic_skeleton(w) for w in vocab}
        cls._cached_domain_vocabulary = vocab
        cls._cached_vocab_skeletons = skeletons
        return vocab, skeletons

    @classmethod
    def align_to_domain_vocabulary(cls, text: str, threshold: float = 0.88) -> str:
        """
        High-Accuracy NLP Hybrid Aligner:
        Combines 50% orthographic similarity (difflib) + 50% acoustic phonetic skeleton match.
        Guarantees accurate projection of speech slips ('glass' -> 'class',
        'lectur' -> 'lecture') into the campus domain vocabulary in <1ms without mutating short common words.
        """
        if not text:
            return ""

        vocab, vocab_skeletons = cls.get_domain_vocabulary()
        tokens = text.split()
        corrected_tokens = []

        for token in tokens:
            lower_token = token.lower()
            # Fast pass: exact matches, protected stopwords, or short words (<=3 chars like 'sky', 'day', 'eye')
            if lower_token in vocab or lower_token in cls.STOPWORDS or len(lower_token) <= 3:
                corrected_tokens.append(token)
                continue

            t_sk = cls.phonetic_skeleton(lower_token)
            best_cand = None
            best_score = threshold

            # Compare against domain vocabulary with length filter
            for cand, c_sk in vocab_skeletons.items():
                if abs(len(cand) - len(lower_token)) > 2:
                    continue
                s_ortho = difflib.SequenceMatcher(None, lower_token, cand).ratio()
                s_phone = difflib.SequenceMatcher(None, t_sk, c_sk).ratio()
                score = 0.5 * s_ortho + 0.5 * s_phone
                if score > best_score:
                    best_score = score
                    best_cand = cand

            if best_cand:
                rep = best_cand
                if token.isupper():
                    rep = rep.upper()
                elif token.istitle():
                    rep = rep.capitalize()
                corrected_tokens.append(rep)
            else:
                corrected_tokens.append(token)

        return " ".join(corrected_tokens)

    @classmethod
    def get_preferred_name(cls, raw_name: str, prefer_english: bool = True) -> str:
        """
        Returns location name formatted according to language preference.
        If prefer_english and name has a '/' (bilingual), returns English name first.
        """
        if not raw_name or "/" not in raw_name:
            return raw_name

        parts = [p.strip() for p in raw_name.split("/")]
        if len(parts) != 2:
            return raw_name

        p0, p1 = parts[0], parts[1]
        malay_indicators = ["makmal", "bilik", "dewan", "tandas", "lobi", "pusat", "penyelidikan", "aras"]
        p0_is_malay = any(ind in p0.lower() for ind in malay_indicators)
        p1_is_malay = any(ind in p1.lower() for ind in malay_indicators)

        if p0_is_malay and not p1_is_malay:
            malay_part, eng_part = p0, p1
        elif p1_is_malay and not p0_is_malay:
            malay_part, eng_part = p1, p0
        else:
            malay_part, eng_part = p0, p1

        if prefer_english:
            return f"{eng_part} ({malay_part})"
        else:
            return f"{malay_part} ({eng_part})"

    # Full-clause restart starters following a self-correction marker
    RESTART_STARTERS = (
        r'(?:where|how|can|could|please|show|take|bring|guide|find|what|which|who|when|'
        r'i\s+want|i\s+need|nak|di\s*mana|macam\s*mana|tolong|bawa|tunjukkan)\b'
    )

    @classmethod
    def clean_stutters_and_repairs(cls, text: str) -> str:
        """
        Repairs human speech stutters, hesitation repeats, and mid-sentence self-corrections
        (e.g. 'where where its the ai no where its the lab program 1' -> 'where is the lab program 1')
        while preserving valid 'room no 1' and negative statements like 'is there no lift'.
        """
        if not text:
            return ""

        s = text.lower().strip()

        # Normalize common STT contractions for spoken questions ("where its" -> "where is")
        s = re.sub(r"\b(where|what|who|how)\s+it'?s\b", r"\1 is", s)
        s = re.sub(r"\b(where|what|who|how)'s\b", r"\1 is", s)
        s = re.sub(r"\bwheres\b", "where is", s)

        # Strip cut-off stammered syllable prefixes before a word ("wh- where" -> "where")
        s = re.sub(r'\b[a-z]{1,2}-\s+([a-z]{2,})\b', r'\1', s)

        # Collapse consecutive 1-word stutters (2+ occurrences: "where where" -> "where")
        s = re.sub(r'\b([a-z]{1,20})(?:[\s,\-]+)\1\b(?!(?:\s*\d))', r'\1', s)
        s = re.sub(r'\b([a-z]{1,20})(?:[\s,\-]+)\1\b', r'\1', s)

        # Collapse consecutive 2-4 word phrase stutters ("where is where is" -> "where is")
        s = re.sub(r'\b((?:[a-z]+\s+){1,3}[a-z]+)(?:[\s,\-]+)\1\b', r'\1', s)

        # Normalize minor punctuation around repair markers
        s = re.sub(r'\s*[—–\-]+\s*', ' ', s)

        # 1. Full clause restart after a repair marker:
        #    "... no where is the lab program 1" -> "where is the lab program 1"
        full_restart_rx = re.compile(
            r'^.+?(?:,\s*|\s+)(?:'
            r'i\s+mean|wait\s+no|no\s+wait|oh\s+wait|actually|sorry|eh\s+bukan|bukan|silap|maksud\s+saya|'
            r'(?<!room\s)(?<!lot\s)(?<!there\s)(?<!is\s)(?<!are\s)(?<!got\s)(?<!have\s)(?<!has\s)(?<!with\s)(?:no|nope|wait)'
            r')(?:,\s*|\s+)(' + cls.RESTART_STARTERS + r'.*)$',
            re.IGNORECASE,
        )
        m_full = full_restart_rx.match(s)
        if m_full:
            s = m_full.group(1).strip()

        # 2. Mid-clause noun/location replacement without repeating the question verb:
        #    "take me to ai lab 2 i mean ai lab 1" -> "take me to ai lab 1"
        #    "where is the ai no the lab program 1" -> "where is the lab program 1"
        mid_repair_rx = re.compile(
            r'^((?:.*?\b)(?:to|at|in|near|for|from|into|is|are|ke|di|dekat))\s+'
            r'(?:(?:the|a|an)\s+)?[a-z0-9\s\-\.\']{1,30}?'
            r'(?:,\s*|\s+)(?:'
            r'i\s+mean|wait\s+no|no\s+wait|oh\s+wait|actually|sorry|eh\s+bukan|bukan|silap|maksud\s+saya|'
            r'(?<!room\s)(?<!lot\s)(?<!there\s)(?<!is\s)(?<!are\s)(?<!got\s)(?<!have\s)(?<!has\s)(?<!with\s)(?:no|nope|wait)'
            r')(?:,\s*|\s+)(?!\d+\b)(.+)$',
            re.IGNORECASE,
        )
        m_mid = mid_repair_rx.match(s)
        if m_mid:
            prefix = m_mid.group(1).strip()
            replacement_tail = m_mid.group(2).strip()
            if replacement_tail:
                s = f"{prefix} {replacement_tail}"

        # Re-collapse any single-word stutter exposed after trimming
        s = re.sub(r'\b([a-z]{1,20})\s+\1\b', r'\1', s)
        return re.sub(r'\s+', ' ', s).strip()

    _COMMON_SHORT_WORDS: Set[str] = {
        "the", "ai", "is", "are", "was", "to", "in", "at", "on", "of", "for", "from",
        "with", "by", "as", "an", "my", "me", "we", "you", "it", "this", "that", "and",
        "or", "but", "not", "no", "yes", "go", "get", "find", "show", "tell", "take",
        "where", "what", "when", "which", "who", "how", "can", "could", "will", "do",
        "lab", "labs", "room", "hall", "lobby", "floor", "level", "block", "lift",
        "stairs", "toilet", "surau", "food", "cafe", "library", "faix", "utem", "ftmk",
        "bk", "dk", "di", "ke", "dari", "dan", "ini", "itu", "ada", "nak", "saya",
        "mana", "boleh", "tolong", "tandas", "bilik", "kuliah", "dewan", "makmal",
    }

    @classmethod
    def repair_split_words(cls, text: str) -> str:
        """
        Repairs misplaced-space typos across adjacent alphabetic words
        (e.g., 'th eai' -> 'the ai') without touching already valid pairs.
        """
        if not text:
            return ""
        domain_vocab, _ = cls.get_domain_vocabulary()
        vocab = set(domain_vocab) | cls._COMMON_SHORT_WORDS

        tokens = text.split()
        if len(tokens) < 2:
            return text

        out: List[str] = []
        i = 0
        while i < len(tokens):
            if i < len(tokens) - 1:
                a = tokens[i]
                b = tokens[i + 1]
                a_low = a.lower()
                b_low = b.lower()
                if (
                    a_low.isalpha()
                    and b_low.isalpha()
                    and not (a_low in vocab and b_low in vocab)
                ):
                    combined = a_low + b_low
                    orig_split = len(a_low)
                    if len(combined) >= 4:
                        splits = sorted(
                            (k for k in range(2, len(combined) - 1) if k != orig_split),
                            key=lambda k: abs(k - orig_split),
                        )
                        repaired = None
                        for k in splits:
                            left = combined[:k]
                            right = combined[k:]
                            if left in vocab and right in vocab:
                                repaired = (left, right)
                                break
                        if repaired is not None:
                            out.append(repaired[0])
                            out.append(repaired[1])
                            i += 2
                            continue
            out.append(tokens[i])
            i += 1
        return " ".join(out)

    @classmethod
    def preprocess_text(cls, text: str) -> str:
        """
        Cleans, fixes typos, repairs stutters, corrects speech-to-text slips, strips fillers, and expands abbreviations.
        """
        if not text:
            return ""

        s = text.lower().strip()

        # 0. Strip vocal hesitation / filler sounds (uh, um, hmm, er, etc.)
        for pattern in cls.FILLER_PATTERNS:
            s = re.sub(pattern, ' ', s, flags=re.IGNORECASE)

        # Clean isolated ellipses or leading punctuation left over by filler words
        s = re.sub(r'[\.\,]+', ' ', s)

        # 0b. Collapse stutters & resolve self-corrections before number/entity expansion
        s = cls.clean_stutters_and_repairs(s)

        # 1. Convert spoken number words to digits (English & Malay)
        for pattern, replacement in cls.NUMBER_WORD_MAP:
            s = re.sub(pattern, replacement, s, flags=re.IGNORECASE)

        # 2. Apply speech-to-text acoustic corrections
        for pattern, replacement in cls.SPEECH_TO_TEXT_CORRECTIONS:
            s = re.sub(pattern, replacement, s, flags=re.IGNORECASE)

        # 3. Apply typo corrections
        for pattern, replacement in cls.TYPO_CORRECTIONS.items():
            s = re.sub(pattern, replacement, s, flags=re.IGNORECASE)

        # 3b. Repair misplaced-space typos (e.g., "th eai" -> "the ai")
        s = cls.repair_split_words(s)

        # 4. Apply domain vocabulary alignment (NLP Word Similarity)
        s = cls.align_to_domain_vocabulary(s)

        # 5. Expand abbreviations
        for pattern, replacement in cls.ABBREVIATION_PATTERNS:
            s = re.sub(pattern, replacement, s, flags=re.IGNORECASE)

        # Normalize multiple spaces
        s = re.sub(r'\s+', ' ', s).strip()
        return s

    @classmethod
    def correct_speech_transcript(cls, transcript: str) -> str:
        """
        Dedicated speech post-processing layer:
        Repairs acoustic slips, homophones, and campus terminology in raw transcripts.
        """
        return cls.preprocess_text(transcript)

    @classmethod
    def is_navigation_intent(cls, text: str) -> bool:
        """
        Detects whether user is commanding navigation or asking for a route/path.
        Resilient against typos like 'short part', 'fastes way', etc.
        """
        clean = cls.preprocess_text(text)
        patterns = [
            r'\bbring me\b',
            r'\btake me\b',
            r'\bguide me\b',
            r'\blead me\b',
            r'\bdirect me\b',
            r'\bshow me\b',
            r'\bshow (?:the )?way\b',
            r'\bshow (?:the )?directions?\b',
            r'\bshow (?:me )?(?:the )?(?:short|shortest|nearest|closest|fastest|quickest)?\s*(?:path|route|way)\b',
            r'\bgive (?:me )?(?:the )?(?:directions?|route|way|path)\b',
            r'\b(?:short|shortest|nearest|closest|fastest|quickest)\s+(?:path|route|way)\b',
            r'\bwalking directions?\b',
            r'\bwalk to\b',
            r'\bhow (?:to|do i|can i)\s+(?:get|go|walk)\b',
            r'\bdirections?\s+(?:to|for)\b',
            r'^(?:please\s+|pls\s+|can\s+you\s+|could\s+you\s+)?directions?\b',
            r'^(?:please\s+|pls\s+|can\s+you\s+|could\s+you\s+)?(?:guide|navigate)\b',
            r'\bnavigate\s+to\b',
            r'\b(?:i\s+)?(?:want|need|would\s+like)\s+to\s+(?:go|walk|get)\b',
            r'\broute\s+to\b',
            r'\bpath\s+to\b',
            r'\bjalan ke\b',
            r'\bnak ke\b',
            r'\bbawa saya\b',
            r'\btunjukkan jalan\b',
        ]
        return any(re.search(p, clean, re.IGNORECASE) for p in patterns)

    @classmethod
    def _resolve_facility_category_location(
        cls, clean: str, raw_lower: str, repository: Any
    ) -> Optional[Dict[str, Any]]:
        """Resolve Surau, Bridge, Toilet, and Stairs using explicit floor/block/landmark cues."""
        joined = f"{clean} {raw_lower}"
        flr_m = re.search(r'\b(?:level|lv|aras|tingkat|floor|l)\s*([1-4])\b', joined)
        flr = int(flr_m.group(1)) if flr_m else None
        blk_m = re.search(r'\bblo(?:ck|k)\s+([a-e])\s*2?\b', joined)
        blk = blk_m.group(1).upper() if blk_m else None

        if re.search(r'\b(surau|prayer|musolla|solat)\b', joined):
            return repository.get("SURAU_BLOCK_A_L1")

        if re.search(r'\b(bridge|skybridge|jambatan|jejantas|walkway)\b', joined):
            f = flr if flr in (2, 3, 4) else 2
            if re.search(r'\b(?:multimedia(?:\s+lab)?\s*[14]?|toilet|end)\b', joined) and re.search(r'\b(?:toilet|end)\b', joined):
                target_flr = flr if flr in (1, 2, 3, 4) else 2
                if blk in ("B", "C") and not re.search(r'\b(?:multimedia|left|block\s*[de]|toilet)\b', joined):
                    return repository.get(f"BRIDGE_RW_END_L{target_flr}")
                return repository.get(f"BRIDGE_LW_END_L{target_flr}")
            if re.search(r'\b(?:cyber|clear|multimedia\s*(?:lab\s*)?4?|wireless)\b', joined):
                return repository.get(f"BRIDGE_CYBER_CLEAR_L{f}")
            if re.search(r'\b(?:ai\s*(?:lab\s*)?3|database\s*(?:lab\s*)?3|db\s*3|skk|systems|advit|programming\s*(?:lab\s*)?3)\b', joined):
                return repository.get(f"BRIDGE_AI3_DB3_L{f}")
            if re.search(r'\b(?:end|hujung)\b', joined):
                ef = flr if flr in (1, 2, 3, 4) else 1
                if blk in ("B", "C"):
                    return repository.get(f"BRIDGE_RW_END_L{ef}")
                return repository.get(f"BRIDGE_LW_END_L{ef}")
            return repository.get(f"BRIDGE_CYBER_CLEAR_L{f}")

        if re.search(r'\b(toilet|toilets|restroom|restrooms|washroom|tandas|bilik\s*air|wc)\b', joined):
            if blk or flr:
                b = blk or ("B" if flr and flr >= 2 else "A")
                f = flr or 1
                return repository.get(f"TOILET_BLOCK_{b}_L{f}")
            return None

        if re.search(r'\b(stair|stairs|staircase|stairwell|tangga)\b', joined):
            f = flr or 1
            if blk:
                return repository.get(f"STAIRS_BLOCK_{blk}_L{f}")
            # Infer block from a named neighboring room ("stairs near ai lab 1")
            stripped = re.sub(r'\b(where|is|are|the|stair|stairs|staircase|stairwell|tangga|near|by|at|in|to|take|me|bring|guide)\b', ' ', clean).strip()
            for loc in repository.get_all():
                if loc.get("category") in ("stairs", "toilet", "bridge", "surau"):
                    continue
                if loc["name"].lower() in stripped or any(a.lower() in stripped for a in loc.get("aliases", []) if len(a) >= 4):
                    nb = loc.get("building", "Block A").split()[-1].upper()
                    nf = loc.get("floor", f)
                    return repository.get(f"STAIRS_BLOCK_{nb}_L{nf}")
            return repository.get(f"STAIRS_BLOCK_A_L{f}")

        return None

    @classmethod
    def find_location(cls, text: str, repository: Any) -> Optional[Dict[str, Any]]:
        """
        Finds a campus location using longest-alias-first resolution and stemming.
        Guarantees that specific names like 'Network Lab 1' are never misidentified
        by generic substrings.
        """
        if not text or not repository:
            return None

        clean = cls.preprocess_text(text)
        raw_clean = text.strip()

        # 1. Exact full-name or alias match ONLY (no partial substring matching,
        #    so unnumbered 'network lab' normalizes to 'network lab 1' rather than
        #    substring-matching 'Network Lab 2' earlier in locations.json)
        all_locs = repository.get_all()
        for candidate_str in (clean, raw_clean.lower()):
            if not candidate_str:
                continue
            for loc in all_locs:
                loc_name = loc["name"].lower()
                if candidate_str == loc_name:
                    return dict(loc)
                if "/" in loc_name and any(candidate_str == part.strip() for part in loc_name.split("/")):
                    return dict(loc)
                if any(candidate_str == a.strip().lower() for a in loc.get("aliases", [])):
                    return dict(loc)

        # 1.5 Facility-category priority so "bridge in front of AI Lab 3",
        #     "Block B Level 2 toilet", "Block B2 stairs", or "surau" select
        #     the facility rather than a neighboring lab mentioned as context.
        fac_hint = cls._resolve_facility_category_location(clean, raw_clean.lower(), repository)
        if fac_hint:
            return fac_hint

        # 2. Longest-alias-first match (cached compiled word-boundary patterns)
        all_locs = repository.get_all()
        loc_count = len(all_locs)
        if cls._cached_alias_patterns is None or cls._cached_alias_patterns[0] != loc_count:
            alias_pairs: List[Tuple[str, Dict[str, Any]]] = []
            for loc in all_locs:
                alias_pairs.append((loc["name"].lower(), loc))
                if "/" in loc["name"]:
                    for part in loc["name"].split("/"):
                        alias_pairs.append((part.strip().lower(), loc))
                for a in loc.get("aliases", []):
                    alias_pairs.append((a.strip().lower(), loc))

            # Sort strictly by length of alias in descending order (longest match wins!)
            alias_pairs.sort(key=lambda x: len(x[0]), reverse=True)
            compiled_pairs = [
                (re.compile(r'\b' + re.escape(alias_text) + r'\b'), loc)
                for alias_text, loc in alias_pairs
                if len(alias_text) >= 3
            ]
            cls._cached_alias_patterns = (loc_count, compiled_pairs)

        compiled_patterns = cls._cached_alias_patterns[1]

        # Check in both preprocessed text and raw lower text
        search_candidates = [clean, raw_clean.lower()]

        for search_str in search_candidates:
            for pattern, loc in compiled_patterns:
                if pattern.search(search_str):
                    return loc

        # 3. Direct Block gateway mapping if user mentions an entire block
        block_match = re.search(r'\bblo(?:ck|k)\s+([a-e])\b', clean)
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
                gw = repository.get(gateways[b_letter])
                if gw:
                    return gw

        # 4. Fallback keyword search
        results = repository.search(clean) or repository.search(raw_clean)
        if results:
            return results[0]

        return None

    @classmethod
    def extract_origin_and_destination(
        cls, message: str, repository: Any
    ) -> Tuple[Optional[Dict[str, Any]], Optional[Dict[str, Any]]]:
        """
        Extracts both origin and destination from user queries, handling typos and variations.
        """
        if not message or not repository:
            return None, None

        clean = cls.preprocess_text(message).rstrip("?.!,")

        patterns = [
            # 1. "to <dest> after [my class/class/event at] <orig>"
            r'(?:.*?\b)?(?:to|ke|towards|head\s+to|walk\s+to|go\s+to|visit)\s+(.+?)\s+(?:after|lepas|selepas)\s+(?:(?:my\s+)?(?:class|lab|lecture|event)\s+(?:at|in|kat|dekat)\s+)?(.+)',
            # 2. "after [my class/class/event at] <orig> ... <dest>"
            r'(?:.*?\b)?(?:after|lepas|selepas)\s+(?:(?:my\s+)?(?:class|lab|lecture|event)\s+(?:at|in|kat|dekat)\s+)?(.+?)(?:,|\s+then|\s+and|\s+so)?\s+(?:i\s+want\s+to\s+go\s+to|i\s+need\s+to\s+go\s+to|how\s+to\s+go\s+to|how\s+do\s+i\s+get\s+to|how\s+can\s+i\s+get\s+to|take\s+me\s+to|bring\s+me\s+to|guide\s+me\s+to|go\s+to|head\s+to|walk\s+to|nak\s+pergi\s+ke|nak\s+ke|to|ke)\s+(.+)',
            # 3. "I am at / currently at / starting from <orig> ... <dest>"
            r'(?:.*?\b)?(?:i\s+am\s+at|i\'m\s+at|im\s+at|currently\s+at|saya\s+di|saya\s+kat|start\s+(?:at|from)|starting\s+(?:at|from))\s+(.+?)(?:,|\s+then|\s+and|\s+so)?\s+(?:how\s+(?:to|do\s+i|can\s+i)\s+(?:get|go|walk)\s+to|take\s+me\s+to|bring\s+me\s+to|guide\s+me\s+to|i\s+want\s+to\s+go\s+to|go\s+to|walk\s+to|head\s+to|nak\s+pergi\s+ke|nak\s+ke|to|ke)\s+(.+)',
            # 4. "from <origin> to <dest>"
            r'\b(?:from|dari)\s+(.+?)\s+(?:to|ke|towards|sampai)\s+(.+)',
            # 5. "between <origin> and <dest>"
            r'\b(?:between|antara)\s+(.+?)\s+(?:and|dan|with|dengan)\s+(.+)',
            # 6. "<dest> from <origin>"
            r'\b(?:to|ke|towards)\s+(.+?)\s+(?:from|dari)\s+(.+)',
            # 7. Direct "<origin> to <dest>"
            r'^(?:can\s+you\s+)?(?:show\s+(?:me\s+)?)?(?:short\s+|shortest\s+|nearest\s+)?(?:path\s+|route\s+)?(?:from\s+)?(.+?)\s+(?:to|ke|towards)\s+(.+)$',
        ]

        for idx, pattern in enumerate(patterns):
            match = re.search(pattern, clean, re.IGNORECASE)
            if match:
                g1, g2 = match.group(1).strip(), match.group(2).strip()
                if idx in (0, 5):  # dest, orig
                    dest_cand, orig_cand = g1, g2
                else:  # orig, dest
                    orig_cand, dest_cand = g1, g2

                # Strip navigational filler words
                filler = r'\b(please|pls|can you|can i|could you|show me|tell me|give me|short|shortest|nearest|fastest|quickest|path|route|way|walk|how to get|how do i get)\b'
                orig_clean = re.sub(filler, '', orig_cand, flags=re.I).strip()
                dest_clean = re.sub(filler, '', dest_cand, flags=re.I).strip()

                orig_loc = cls.find_location(orig_clean, repository) or cls.find_location(orig_cand, repository)
                dest_loc = cls.find_location(dest_clean, repository) or cls.find_location(dest_cand, repository)

                if orig_loc and dest_loc:
                    return orig_loc, dest_loc

        return None, None
