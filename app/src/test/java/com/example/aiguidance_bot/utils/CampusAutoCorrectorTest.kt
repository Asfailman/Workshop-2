package com.example.aiguidance_bot.utils

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class CampusAutoCorrectorTest {

    @Test
    fun repairSplitWords_fixesMisplacedSpaceInTheAi() {
        assertEquals("the ai", CampusAutoCorrector.repairSplitWords("th eai"))
        assertEquals("where is the ai lab", CampusAutoCorrector.repairSplitWords("where is th eai lab"))
    }

    @Test
    fun repairSplitWords_preservesValidShortWordPairsAndNumbers() {
        assertEquals("in ai", CampusAutoCorrector.repairSplitWords("in ai"))
        assertEquals("to bk 2", CampusAutoCorrector.repairSplitWords("to bk 2"))
        assertEquals("at dk", CampusAutoCorrector.repairSplitWords("at dk"))
        assertEquals("di ke", CampusAutoCorrector.repairSplitWords("di ke"))
    }

    @Test
    fun autoReplaceLastTokens_fixesTypoAndSplitOnTrailingSpace() {
        val typoRes = CampusAutoCorrector.autoReplaceLastTokens("libary ", 7)
        assertNotNull(typoRes)
        assertEquals("library ", typoRes!!.updatedText)
        assertEquals(8, typoRes.newCursorPos)

        val splitRes = CampusAutoCorrector.autoReplaceLastTokens("th eai ", 7)
        assertNotNull(splitRes)
        assertEquals("the ai ", splitRes!!.updatedText)
        assertEquals(7, splitRes.newCursorPos)
    }

    @Test
    fun autoReplaceLastTokens_preservesTrailingPunctuation() {
        val res = CampusAutoCorrector.autoReplaceLastTokens("libary? ", 8)
        assertNotNull(res)
        assertEquals("library? ", res!!.updatedText)
    }

    @Test
    fun autoReplaceLastTokens_handlesWhitespaceAndValidMalayGracefully() {
        assertNull(CampusAutoCorrector.autoReplaceLastTokens("   ", 3))
        assertNull(CampusAutoCorrector.autoReplaceLastTokens("", 0))
        assertNull(CampusAutoCorrector.autoReplaceLastTokens("saya nak ke tandas ", 19))
        assertNull(CampusAutoCorrector.autoReplaceLastTokens("bk 2 ", 5))
    }

    @Test
    fun suggest_returnsCampusPhraseCorrectionForBillyKulia() {
        val suggestions = CampusAutoCorrector.suggest("billy kulia")
        assertTrue(suggestions.any { it.fullText.contains("Bilik Kuliah", ignoreCase = true) })
    }

    @Test
    fun correctOnSend_fixesCombinedSplitAndTypoAndReportsChanged() {
        val res = CampusAutoCorrector.correctOnSend("where is th eai libary")
        assertTrue(res.wasChanged)
        assertEquals("where is the ai library", res.correctedText)
    }

    @Test
    fun correctOnSend_leavesValidDomainAcronymsAndRoomsUnchanged() {
        val res = CampusAutoCorrector.correctOnSend("FAIX UTeM Bilik Kuliah 2")
        assertFalse(res.wasChanged)
        assertEquals("FAIX UTeM Bilik Kuliah 2", res.correctedText)
    }
}
