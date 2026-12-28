package com.example.aiguidance_bot.ui

import com.example.aiguidance_bot.telemetry.ReemanSavedPosition
import com.example.aiguidance_bot.telemetry.SpeakingInfoPoint

/**
 * Pure Kotlin helpers for deleting, reordering, and repositioning Loop / Speaking Tour points.
 * Default-named points (matching `<prefix><number>`, e.g. `W1`, `P2`, `I1`) are automatically
 * renumbered while custom user-entered names are preserved unchanged.
 */
object PointListEditor {

    private fun renumberPositions(
        list: List<ReemanSavedPosition>,
        prefix: String
    ): List<ReemanSavedPosition> {
        val defaultPattern = Regex("^${Regex.escape(prefix)}\\d+$")
        return list.mapIndexed { idx, pt ->
            val newName = if (defaultPattern.matches(pt.name)) "$prefix${idx + 1}" else pt.name
            if (newName == pt.name) pt else pt.copy(name = newName)
        }
    }

    private fun renumberInfoPoints(
        list: List<SpeakingInfoPoint>,
        prefix: String
    ): List<SpeakingInfoPoint> {
        val defaultPattern = Regex("^${Regex.escape(prefix)}\\d+$")
        return list.mapIndexed { idx, ip ->
            val newName = if (defaultPattern.matches(ip.name)) "$prefix${idx + 1}" else ip.name
            if (newName == ip.name) ip else ip.copy(name = newName)
        }
    }

    fun deleteAndRenumberPositions(
        list: List<ReemanSavedPosition>,
        index: Int,
        prefix: String
    ): List<ReemanSavedPosition> {
        if (index !in list.indices) return list
        val updated = list.toMutableList().also { it.removeAt(index) }
        return renumberPositions(updated, prefix)
    }

    fun deleteAndRenumberInfoPoints(
        list: List<SpeakingInfoPoint>,
        index: Int,
        prefix: String
    ): List<SpeakingInfoPoint> {
        if (index !in list.indices) return list
        val updated = list.toMutableList().also { it.removeAt(index) }
        return renumberInfoPoints(updated, prefix)
    }

    fun movePosition(
        list: List<ReemanSavedPosition>,
        fromIndex: Int,
        toIndex: Int,
        prefix: String
    ): List<ReemanSavedPosition> {
        if (fromIndex !in list.indices || toIndex !in list.indices || fromIndex == toIndex) {
            return list
        }
        val updated = list.toMutableList()
        val item = updated.removeAt(fromIndex)
        updated.add(toIndex, item)
        return renumberPositions(updated, prefix)
    }

    fun moveInfoPoint(
        list: List<SpeakingInfoPoint>,
        fromIndex: Int,
        toIndex: Int,
        prefix: String
    ): List<SpeakingInfoPoint> {
        if (fromIndex !in list.indices || toIndex !in list.indices || fromIndex == toIndex) {
            return list
        }
        val updated = list.toMutableList()
        val item = updated.removeAt(fromIndex)
        updated.add(toIndex, item)
        return renumberInfoPoints(updated, prefix)
    }

    fun reposition(
        list: List<ReemanSavedPosition>,
        index: Int,
        newX: Double,
        newY: Double
    ): List<ReemanSavedPosition> {
        if (index !in list.indices) return list
        return list.mapIndexed { idx, pt ->
            if (idx == index) pt.copy(x = newX, y = newY) else pt
        }
    }

    fun repositionInfo(
        list: List<SpeakingInfoPoint>,
        index: Int,
        newX: Double,
        newY: Double
    ): List<SpeakingInfoPoint> {
        if (index !in list.indices) return list
        return list.mapIndexed { idx, ip ->
            if (idx == index) ip.copy(x = newX, y = newY) else ip
        }
    }
}
