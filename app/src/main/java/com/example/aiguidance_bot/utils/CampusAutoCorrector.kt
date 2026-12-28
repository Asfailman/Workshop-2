package com.example.aiguidance_bot.utils

import com.example.aiguidance_bot.data.FtmkLocationDatabase
import kotlin.math.abs
import kotlin.math.min

data class AutoReplaceResult(
    val updatedText: String,
    val newCursorPos: Int,
    val originalSegment: String,
    val replacementSegment: String
)

data class CorrectionSuggestion(
    val label: String,
    val fullText: String
)

data class SendCorrectionResult(
    val correctedText: String,
    val wasChanged: Boolean,
    val originalText: String
)

/**
 * CampusAutoCorrector
 *
 * Zero-dependency, offline-capable, domain-aware autocorrect engine for typed campus chat queries.
 * Supports three UX modes:
 * 1) Auto-replace on space (high-confidence typos and misplaced-space pairs like "th eai" -> "the ai")
 * 2) Live suggestions (medium-confidence fuzzy matches & campus phrase normalizations)
 * 3) Auto-fix on send (final safety pass catching trailing words and multi-word errors)
 */
object CampusAutoCorrector {

    private val HIGH_CONFIDENCE_TYPOS: Map<String, String> = mapOf(
        // Common English typing slips
        "teh" to "the",
        "hte" to "the",
        "th" to "the",
        "wher" to "where",
        "whre" to "where",
        "wehere" to "where",
        "wiht" to "with",
        "taht" to "that",
        "adn" to "and",
        "yuo" to "you",
        "fomr" to "from",
        "abuot" to "about",
        "shwo" to "show",
        "giude" to "guide",
        "gude" to "guide",
        "dircetion" to "direction",
        "dircetions" to "directions",
        "dirction" to "direction",
        "dirctions" to "directions",
        "directoin" to "direction",
        "plase" to "please",
        "pleas" to "please",
        "hellp" to "help",
        "opne" to "open",
        "opning" to "opening",
        "hoours" to "hours",
        "hourse" to "hours",
        "lcoation" to "location",
        "loaction" to "location",
        "locatoin" to "location",
        "flor" to "floor",
        "floo" to "floor",
        "levl" to "level",
        "lvel" to "level",
        "builidng" to "building",
        "bulding" to "building",
        "neares" to "nearest",
        "nerest" to "nearest",
        "neraby" to "nearby",
        "thnak" to "thank",
        "thnaks" to "thanks",
        "tahnks" to "thanks",
        "thx" to "thanks",

        // Campus & domain terms
        "libary" to "library",
        "libray" to "library",
        "librry" to "library",
        "libarary" to "library",
        "toliet" to "toilet",
        "toielt" to "toilet",
        "tolet" to "toilet",
        "toilt" to "toilet",
        "restrrom" to "restroom",
        "restrom" to "restroom",
        "restoom" to "restroom",
        "fiax" to "FAIX",
        "fxai" to "FAIX",
        "utme" to "UTeM",
        "utem" to "UTeM",
        "ftkm" to "FTMK",
        "ftmk" to "FTMK",
        "loby" to "lobby",
        "looby" to "lobby",
        "caef" to "cafe",
        "cafeteria" to "cafeteria",
        "cafetria" to "cafeteria",
        "caftria" to "cafeteria",
        "srurau" to "surau",
        "surua" to "surau",
        "lecutre" to "lecture",
        "lectrue" to "lecture",
        "lectre" to "lecture",
        "rooom" to "room",
        "progrmaming" to "programming",
        "programing" to "programming",
        "progamming" to "programming",
        "cybersecuity" to "cybersecurity",
        "cybersecrity" to "cybersecurity",
        "cybesecurity" to "cybersecurity",
        "artifical" to "artificial",
        "artficial" to "artificial",
        "inteligence" to "intelligence",
        "intelligense" to "intelligence",
        "multimeda" to "multimedia",
        "multimeida" to "multimedia",
        "datbase" to "database",
        "databse" to "database",
        "netwrok" to "network",
        "netork" to "network",
        "softwre" to "software",
        "sofware" to "software",
        "enginnering" to "engineering",
        "enginering" to "engineering",
        "engneering" to "engineering",
        "securty" to "security",
        "semnar" to "seminar",
        "seminer" to "seminar",
        "meetng" to "meeting",
        "meating" to "meeting",
        "wrksop" to "workshop",
        "workshp" to "workshop",
        "staits" to "stairs",
        "elevater" to "elevator",
        "eleavtor" to "elevator",
        "tands" to "tandas",
        "tandass" to "tandas",
        "makml" to "makmal",
        "makmla" to "makmal",
        "kulia" to "kuliah",
        "kulih" to "kuliah",
        "bilk" to "bilik",
        "bili" to "bilik",
        "dewn" to "dewan",
        "dwan" to "dewan",
        "tangaa" to "tangga",
        "tanga" to "tangga",
        "perpustakan" to "perpustakaan",
        "tingkt" to "tingkat"
    )

    private val MERGED_WORD_SPLITS: Map<String, String> = mapOf(
        "theai" to "the ai",
        "ailab" to "AI Lab",
        "thelab" to "the lab",
        "whereis" to "where is",
        "howto" to "how to",
        "cani" to "can i",
        "findai" to "find ai",
        "dimana" to "di mana",
        "bilikkuliah" to "Bilik Kuliah",
        "dewankuliah" to "Dewan Kuliah",
        "progLab" to "Programming Lab",
        "proglab" to "Programming Lab"
    )

    // Ambiguous / phrase-level corrections better surfaced as live suggestions or on-send fixes
    private val PHRASE_SUGGESTIONS: List<Pair<Regex, String>> = listOf(
        Regex("""(?i)\bbilly\s*kulia\b""") to "Bilik Kuliah",
        Regex("""(?i)\bbillie\s*kulia\b""") to "Bilik Kuliah",
        Regex("""(?i)\bbilik\s*kulia\b""") to "Bilik Kuliah",
        Regex("""(?i)\bthe\s+one\s+kulia\b""") to "Dewan Kuliah",
        Regex("""(?i)\bsoft\s*eng\b""") to "Software Engineering Lab",
        Regex("""(?i)\bprog\s*lab\b""") to "Programming Lab",
        Regex("""(?i)\bnet\s*lab\b""") to "Network Lab",
        Regex("""(?i)\bdb\s*lab\b""") to "Database Lab",
        Regex("""(?i)\bmulti\s*lab\b""") to "Multimedia Lab",
        Regex("""(?i)\bvr\s*lab\b""") to "Virtual Reality Lab"
    )

    // Protected acronyms / valid terms that must never be fuzzy-rewritten
    private val PROTECTED_TOKENS: Set<String> = setOf(
        "ai", "bk", "dk", "faix", "utem", "ftmk", "c-act", "cact", "vr", "ccna", "ccnp",
        "mtds", "pet", "skk", "biti", "bitd", "cmerp", "ideal", "is3", "advit", "inforsnet",
        "biocore", "optimass", "clear", "recap", "huawei", "ok", "hi", "hey"
    )

    private val CORE_ENGLISH_AND_MALAY_WORDS: Set<String> = setOf(
        // English common & navigation words
        "the", "is", "are", "was", "where", "what", "when", "which", "who", "how", "can", "could",
        "would", "should", "will", "do", "does", "did", "to", "in", "at", "on", "of", "for", "from",
        "with", "by", "as", "an", "a", "my", "me", "i", "we", "you", "it", "this", "that", "there",
        "here", "and", "or", "but", "not", "no", "yes", "go", "get", "find", "show", "tell", "take",
        "bring", "guide", "walk", "turn", "left", "right", "up", "down", "near", "nearby", "nearest",
        "next", "beside", "behind", "front", "between", "about", "info", "information", "open", "close",
        "opening", "closing", "hours", "hour", "time", "today", "now", "please", "help", "thank",
        "thanks", "hello", "hey", "hi", "good", "morning", "afternoon", "evening", "bye", "stop",
        "room", "rooms", "lab", "labs", "class", "classes", "classroom", "lecture", "hall", "lobby",
        "main", "entrance", "exit", "floor", "level", "block", "building", "wing", "stairs", "stair",
        "lift", "elevator", "bridge", "skybridge", "toilet", "toilets", "restroom", "washroom", "surau",
        "prayer", "food", "eat", "cafe", "cafeteria", "drink", "coffee", "water", "library", "office",
        "meeting", "discussion", "studio", "workshop", "center", "research", "admin", "administrative",
        "direction", "directions", "route", "path", "way", "map", "step", "steps", "distance", "far",
        "artificial", "intelligence", "cybersecurity", "software", "engineering", "programming",
        "database", "network", "multimedia", "security", "wireless", "robotics", "systems", "hardware",
        "computer", "games", "virtual", "reality", "audio", "recording", "shooting", "theatre",
        "executive", "seminar", "student", "students", "common", "fiber", "optic", "esport", "sport",
        "short", "ground", "first", "second", "third", "fourth", "one", "two", "three", "four",

        // Malay common & navigation words
        "di", "ke", "dari", "dan", "atau", "yang", "ini", "itu", "ada", "tiada", "tak", "tidak",
        "saya", "aku", "awak", "anda", "kami", "kita", "nak", "mahu", "hendak", "boleh", "tolong",
        "tunjuk", "tunjukkan", "bawa", "bantu", "cari", "pergi", "jalan", "terus", "kiri", "kanan",
        "mana", "macam", "bagaimana", "siapa", "apa", "bila", "berapa", "buka", "tutup", "waktu",
        "masa", "sekarang", "hari", "terima", "kasih", "selamat", "pagi", "petang", "malam", "maaf",
        "dekat", "sebelah", "depan", "belakang", "antara", "paling", "bilik", "kuliah", "dewan",
        "makmal", "bengkel", "blok", "aras", "tingkat", "lobi", "pintu", "utama", "tandas", "surau",
        "makan", "makanan", "kafe", "kafeteria", "minum", "perpustakaan", "tangga", "lif", "jejantas",
        "pejabat", "mesyuarat", "bincang", "penyelidikan", "kejuruteraan", "perisian", "pengaturcaraan",
        "pangkalan", "data", "rangkaian", "keselamatan", "robotik", "sistem", "perkakasan", "tanpa",
        "wayar", "pelajar", "umum", "pentadbiran", "realiti", "maya", "rakaman", "pengambaran", "sayap",
        "hujung", "atas", "bawah", "laluan", "peta", "jarak", "jauh", "sila", "dah", "sudah", "belum",
        "juga", "dengan", "untuk", "pada", "dalam", "luar", "tempat", "lokasi", "arah"
    )

    // Lazy dictionary derived from FtmkLocationDatabase + core bilingual vocabulary
    private val vocabulary: Set<String> by lazy {
        val words = mutableSetOf<String>()
        words.addAll(CORE_ENGLISH_AND_MALAY_WORDS)
        words.addAll(PROTECTED_TOKENS)
        for (room in FtmkLocationDatabase.rooms) {
            listOf(room.nameEnglish, room.nameMalay, room.block, room.category).forEach { field ->
                field.split(Regex("""[^A-Za-z0-9\-]+"""))
                    .map { it.lowercase() }
                    .filter { it.length >= 2 && it.any { ch -> ch.isLetter() } }
                    .forEach { words.add(it) }
            }
        }
        words
    }

    // Words eligible as fuzzy correction targets (avoid super short words causing noise)
    private val fuzzyTargets: List<String> by lazy {
        vocabulary
            .filter { it.length >= 4 && it.all { ch -> ch.isLetter() } }
            .sorted()
    }

    private fun splitTokenPunctuation(raw: String): Triple<String, String, String> {
        val start = raw.indexOfFirst { it.isLetterOrDigit() }
        if (start == -1) return Triple(raw, "", "")
        val end = raw.indexOfLast { it.isLetterOrDigit() }
        return Triple(
            raw.substring(0, start),
            raw.substring(start, end + 1),
            raw.substring(end + 1)
        )
    }

    private fun isValidKnownWord(word: String): Boolean {
        val lower = word.lowercase()
        if (lower.isEmpty()) return false
        if (lower.any { it.isDigit() }) return true
        return lower in vocabulary
    }

    private fun isPureAlpha(word: String): Boolean =
        word.isNotEmpty() && word.all { it.isLetter() }

    private fun preserveSimpleCase(original: String, replacement: String): String {
        if (original.isEmpty() || replacement.isEmpty()) return replacement
        // Keep intentional uppercase/mixed acronyms like FAIX, UTeM, FTMK, AI Lab
        if (replacement.any { it.isUpperCase() }) return replacement
        if (original.length > 1 && original.all { it.isUpperCase() }) {
            return replacement.uppercase()
        }
        if (original[0].isUpperCase() && original.drop(1).all { it.isLowerCase() }) {
            return replacement.replaceFirstChar { it.uppercaseChar() }
        }
        return replacement
    }

    private fun tryRepairWordPair(leftRaw: String, rightRaw: String): Pair<String, String>? {
        val (lPre, lCore, lPost) = splitTokenPunctuation(leftRaw)
        val (rPre, rCore, rPost) = splitTokenPunctuation(rightRaw)

        // Do not alter tokens with internal punctuation, digits, or already valid pairs
        if (lPost.isNotEmpty() || rPre.isNotEmpty()) return null
        if (!isPureAlpha(lCore) || !isPureAlpha(rCore)) return null

        val lLower = lCore.lowercase()
        val rLower = rCore.lowercase()
        if (isValidKnownWord(lLower) && isValidKnownWord(rLower)) return null

        val combined = lLower + rLower
        val origSplit = lLower.length
        if (combined.length < 4) return null

        // Test splits closest to the original boundary first (offset 1, 2, then rest)
        val candidateSplits = (2..combined.length - 2)
            .filter { it != origSplit }
            .sortedBy { abs(it - origSplit) }

        for (k in candidateSplits) {
            val newLeft = combined.substring(0, k)
            val newRight = combined.substring(k)
            if (newLeft in vocabulary && newRight in vocabulary) {
                return Pair("$lPre$newLeft", "$newRight$rPost")
            }
        }
        return null
    }

    /**
     * Repairs misplaced-space typos across adjacent alphabetic words (e.g., "th eai" -> "the ai")
     * without disturbing already valid short word pairs (e.g., "in ai", "to bk 2", "di ke").
     */
    fun repairSplitWords(text: String): String {
        if (text.isBlank()) return text
        val tokenRegex = Regex("""\S+""")
        val matches = tokenRegex.findAll(text).toList()
        if (matches.size < 2) return text

        val result = StringBuilder(text)
        var offset = 0
        var i = 0
        while (i < matches.size - 1) {
            val m1 = matches[i]
            val m2 = matches[i + 1]
            val gap = text.substring(m1.range.last + 1, m2.range.first)
            if (gap.all { it == ' ' }) {
                val repaired = tryRepairWordPair(m1.value, m2.value)
                if (repaired != null) {
                    val replacement = "${repaired.first}$gap${repaired.second}"
                    val start = m1.range.first + offset
                    val end = m2.range.last + 1 + offset
                    val oldLen = end - start
                    result.replace(start, end, replacement)
                    offset += replacement.length - oldLen
                    i += 2
                    continue
                }
            }
            i += 1
        }
        return result.toString()
    }

    private fun damerauLevenshtein(a: String, b: String): Int {
        val lenA = a.length
        val lenB = b.length
        if (lenA == 0) return lenB
        if (lenB == 0) return lenA
        if (abs(lenA - lenB) > 2) return 3

        val dp = Array(lenA + 1) { IntArray(lenB + 1) }
        for (i in 0..lenA) dp[i][0] = i
        for (j in 0..lenB) dp[0][j] = j

        for (i in 1..lenA) {
            for (j in 1..lenB) {
                val cost = if (a[i - 1] == b[j - 1]) 0 else 1
                dp[i][j] = min(
                    min(dp[i - 1][j] + 1, dp[i][j - 1] + 1),
                    dp[i - 1][j - 1] + cost
                )
                if (i > 1 && j > 1 && a[i - 1] == b[j - 2] && a[i - 2] == b[j - 1]) {
                    dp[i][j] = min(dp[i][j], dp[i - 2][j - 2] + cost)
                }
            }
        }
        return dp[lenA][lenB]
    }

    private fun correctSingleWordHighConfidence(rawWord: String): String? {
        val (pre, core, post) = splitTokenPunctuation(rawWord)
        if (!isPureAlpha(core)) return null
        val lower = core.lowercase()
        if (lower in PROTECTED_TOKENS || lower.length <= 1) return null

        // Check explicit merged words first
        MERGED_WORD_SPLITS[lower]?.let { split ->
            return "$pre$split$post"
        }

        // Skip if word is already valid and not in explicit typo map
        val explicit = HIGH_CONFIDENCE_TYPOS[lower]
        if (explicit != null) {
            // Preserve exact casing for acronyms like FAIX / UTeM / FTMK
            if (lower == explicit.lowercase()) return null
            val adjusted = preserveSimpleCase(core, explicit)
            return if (adjusted != core) "$pre$adjusted$post" else null
        }

        if (lower in vocabulary) return null

        // Unambiguous single edit distance match for words >= 5 chars
        if (lower.length >= 5) {
            val matches = fuzzyTargets.filter { target ->
                abs(target.length - lower.length) <= 1 && damerauLevenshtein(lower, target) == 1
            }
            if (matches.size == 1) {
                val adjusted = preserveSimpleCase(core, matches.first())
                return if (adjusted != core) "$pre$adjusted$post" else null
            }
        }
        return null
    }

    /**
     * Triggered when the user types a trailing space.
     * Replaces only the last token (or last two tokens for misplaced-space repairs like "th eai ").
     */
    fun autoReplaceLastTokens(text: String, cursorPos: Int): AutoReplaceResult? {
        if (text.isEmpty() || cursorPos <= 0 || cursorPos > text.length) return null
        if (text[cursorPos - 1] != ' ') return null

        val beforeSpace = text.substring(0, cursorPos - 1)
        if (beforeSpace.isBlank()) return null

        val tokenRegex = Regex("""\S+""")
        val matches = tokenRegex.findAll(beforeSpace).toList()
        if (matches.isEmpty()) return null

        // 1) Try misplaced-space repair on the last two tokens
        if (matches.size >= 2) {
            val prev = matches[matches.size - 2]
            val last = matches.last()
            val gap = beforeSpace.substring(prev.range.last + 1, last.range.first)
            if (gap.all { it == ' ' }) {
                val repaired = tryRepairWordPair(prev.value, last.value)
                if (repaired != null) {
                    val originalSegment = "${prev.value}$gap${last.value}"
                    val replacementSegment = "${repaired.first}$gap${repaired.second}"
                    val updated = text.replaceRange(prev.range.first, last.range.last + 1, replacementSegment)
                    val delta = replacementSegment.length - originalSegment.length
                    return AutoReplaceResult(
                        updatedText = updated,
                        newCursorPos = (cursorPos + delta).coerceIn(0, updated.length),
                        originalSegment = originalSegment,
                        replacementSegment = replacementSegment
                    )
                }
            }
        }

        // 2) Try high-confidence correction on the last single token
        val last = matches.last()
        val fixedLast = correctSingleWordHighConfidence(last.value)
        if (fixedLast != null && fixedLast != last.value) {
            val updated = text.replaceRange(last.range.first, last.range.last + 1, fixedLast)
            val delta = fixedLast.length - last.value.length
            return AutoReplaceResult(
                updatedText = updated,
                newCursorPos = (cursorPos + delta).coerceIn(0, updated.length),
                originalSegment = last.value,
                replacementSegment = fixedLast
            )
        }

        return null
    }

    /**
     * Generates up to 3 live tappable suggestions for the bar above the input box.
     */
    fun suggest(text: String): List<CorrectionSuggestion> {
        val trimmed = text.trim()
        if (trimmed.length < 2) return emptyList()

        val suggestions = LinkedHashMap<String, CorrectionSuggestion>()

        // 1) Misplaced-space repair suggestion
        val splitRepaired = repairSplitWords(trimmed)
        if (!splitRepaired.equals(trimmed, ignoreCase = false)) {
            suggestions[splitRepaired.lowercase()] = CorrectionSuggestion(
                label = splitRepaired,
                fullText = splitRepaired
            )
        }

        // 2) Phrase-level campus normalizations (e.g., "billy kulia" -> "Bilik Kuliah")
        for ((regex, replacement) in PHRASE_SUGGESTIONS) {
            if (regex.containsMatchIn(trimmed)) {
                val full = regex.replace(trimmed, replacement)
                if (!full.equals(trimmed, ignoreCase = true)) {
                    suggestions[full.lowercase()] = CorrectionSuggestion(
                        label = replacement,
                        fullText = full
                    )
                }
            }
        }

        // 3) Last token fuzzy suggestions (for words not yet valid)
        val tokenRegex = Regex("""\S+""")
        val lastMatch = tokenRegex.findAll(trimmed).lastOrNull()
        if (lastMatch != null) {
            val (pre, core, post) = splitTokenPunctuation(lastMatch.value)
            val lower = core.lowercase()
            if (isPureAlpha(core) && lower.length >= 3 && lower !in PROTECTED_TOKENS) {
                val explicit = HIGH_CONFIDENCE_TYPOS[lower] ?: MERGED_WORD_SPLITS[lower]
                if (explicit != null && !explicit.equals(core, ignoreCase = true)) {
                    val fixed = preserveSimpleCase(core, explicit)
                    val full = trimmed.replaceRange(lastMatch.range.first, lastMatch.range.last + 1, "$pre$fixed$post")
                    suggestions[full.lowercase()] = CorrectionSuggestion(
                        label = fixed,
                        fullText = full
                    )
                } else if (lower !in vocabulary && lower.length >= 4) {
                    val maxDist = if (lower.length >= 6) 2 else 1
                    fuzzyTargets
                        .mapNotNull { target ->
                            val d = damerauLevenshtein(lower, target)
                            if (d in 1..maxDist) target to d else null
                        }
                        .sortedBy { it.second }
                        .take(3)
                        .forEach { (candidate, _) ->
                            val fixed = preserveSimpleCase(core, candidate)
                            val full = trimmed.replaceRange(
                                lastMatch.range.first,
                                lastMatch.range.last + 1,
                                "$pre$fixed$post"
                            )
                            val key = full.lowercase()
                            if (!suggestions.containsKey(key)) {
                                suggestions[key] = CorrectionSuggestion(label = fixed, fullText = full)
                            }
                        }
                }
            }
        }

        return suggestions.values.take(3)
    }

    /**
     * Final correction pass executed when the user taps Send.
     */
    fun correctOnSend(text: String): SendCorrectionResult {
        val original = text.trim()
        if (original.isEmpty()) {
            return SendCorrectionResult(original, wasChanged = false, originalText = original)
        }

        // 1) Repair misplaced spaces ("th eai" -> "the ai")
        var current = repairSplitWords(original)

        // 2) Apply safe phrase normalizations
        for ((regex, replacement) in PHRASE_SUGGESTIONS) {
            if (regex.containsMatchIn(current)) {
                current = regex.replace(current, replacement)
            }
        }

        // 3) Apply high-confidence word-by-word corrections (preserving punctuation & acronyms)
        val tokenRegex = Regex("""\S+""")
        val matches = tokenRegex.findAll(current).toList()
        if (matches.isNotEmpty()) {
            val sb = StringBuilder(current)
            var offset = 0
            for (m in matches) {
                val fixed = correctSingleWordHighConfidence(m.value)
                if (fixed != null && fixed != m.value) {
                    val start = m.range.first + offset
                    val end = m.range.last + 1 + offset
                    sb.replace(start, end, fixed)
                    offset += fixed.length - m.value.length
                }
            }
            current = sb.toString()
        }

        current = current.trim()
        return SendCorrectionResult(
            correctedText = current,
            wasChanged = current != original,
            originalText = original
        )
    }
}
