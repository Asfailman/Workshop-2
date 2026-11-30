package com.example.aiguidance_bot.utils

import android.graphics.Color
import android.graphics.Typeface
import android.text.Spannable
import android.text.SpannableStringBuilder
import android.text.style.ForegroundColorSpan
import android.text.style.RelativeSizeSpan
import android.text.style.StyleSpan

/**
 * Converts lightweight Markdown (**bold**, *italic*, ### Headings, * bullets)
 * into native Android spans so literal asterisks or hash marks are never displayed.
 */
object MarkdownTextFormatter {

    private val HEADER_REGEX = Regex("""^\s{0,3}(#{1,4})\s+(.+)$""")
    private val BULLET_REGEX = Regex("""^(\s*)[*\-]\s+(.+)$""")
    private val TOKEN_REGEX = Regex("""\*\*(.+?)\*\*|\*(.+?)\*|`(.+?)`""")

    fun format(raw: String): CharSequence {
        if (raw.isBlank()) return raw

        val builder = SpannableStringBuilder()
        val lines = raw.replace("\r\n", "\n").split("\n")

        lines.forEachIndexed { lineIdx, rawLine ->
            if (lineIdx > 0) builder.append("\n")

            var line = rawLine
            var isHeader = false

            HEADER_REGEX.matchEntire(line)?.let { m ->
                isHeader = true
                line = m.groupValues[2].trim()
            } ?: BULLET_REGEX.matchEntire(line)?.let { m ->
                line = "${m.groupValues[1]}• ${m.groupValues[2]}"
            }

            val lineStart = builder.length
            appendFormattedInline(builder, line)
            val lineEnd = builder.length

            if (isHeader && lineEnd > lineStart) {
                builder.setSpan(StyleSpan(Typeface.BOLD), lineStart, lineEnd, Spannable.SPAN_EXCLUSIVE_EXCLUSIVE)
                builder.setSpan(RelativeSizeSpan(1.06f), lineStart, lineEnd, Spannable.SPAN_EXCLUSIVE_EXCLUSIVE)
                builder.setSpan(ForegroundColorSpan(Color.parseColor("#0F172A")), lineStart, lineEnd, Spannable.SPAN_EXCLUSIVE_EXCLUSIVE)
            }
        }
        return builder
    }

    private fun appendFormattedInline(builder: SpannableStringBuilder, line: String) {
        var cursor = 0
        for (match in TOKEN_REGEX.findAll(line)) {
            if (match.range.first > cursor) {
                builder.append(stripStrayMarkers(line.substring(cursor, match.range.first)))
            }
            val boldContent = match.groupValues[1]
            val italicContent = match.groupValues[2]
            val codeContent = match.groupValues[3]

            val spanStart = builder.length
            when {
                boldContent.isNotEmpty() -> {
                    builder.append(boldContent)
                    builder.setSpan(StyleSpan(Typeface.BOLD), spanStart, builder.length, Spannable.SPAN_EXCLUSIVE_EXCLUSIVE)
                }
                italicContent.isNotEmpty() -> {
                    builder.append(italicContent)
                    builder.setSpan(StyleSpan(Typeface.ITALIC), spanStart, builder.length, Spannable.SPAN_EXCLUSIVE_EXCLUSIVE)
                }
                else -> {
                    builder.append(codeContent)
                    builder.setSpan(StyleSpan(Typeface.BOLD), spanStart, builder.length, Spannable.SPAN_EXCLUSIVE_EXCLUSIVE)
                }
            }
            cursor = match.range.last + 1
        }
        if (cursor < line.length) {
            builder.append(stripStrayMarkers(line.substring(cursor)))
        }
    }

    private fun stripStrayMarkers(text: String): String =
        text.replace("**", "")
}
