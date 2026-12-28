package com.example.aiguidance_bot.ui

import android.content.Intent
import android.content.res.ColorStateList
import android.graphics.Color
import android.util.TypedValue
import android.view.LayoutInflater
import android.view.View
import android.view.ViewGroup
import android.widget.Button
import android.widget.ImageView
import android.widget.LinearLayout
import android.widget.ProgressBar
import android.widget.TextView
import androidx.recyclerview.widget.RecyclerView
import com.example.aiguidance_bot.R
import com.example.aiguidance_bot.data.ChatMessage
import com.example.aiguidance_bot.data.DirectionStep
import com.example.aiguidance_bot.data.Sender
import com.example.aiguidance_bot.utils.MapShareQrHelper
import com.example.aiguidance_bot.utils.MarkdownTextFormatter
import com.example.aiguidance_bot.utils.StepPreviewHelper
import com.google.android.material.card.MaterialCardView
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

class ChatAdapter(
    private var messages: List<ChatMessage> = emptyList(),
    private var fontSizeSp: Float = 16f,
    private var isDarkMode: Boolean = false,
    private val onSpeakStep: ((String) -> Unit)? = null
) : RecyclerView.Adapter<RecyclerView.ViewHolder>() {

    private val activeStepByMsgId = mutableMapOf<String, Int>()

    fun submitMessages(newMessages: List<ChatMessage>) {
        messages = newMessages.toList()
        notifyDataSetChanged()
    }

    fun updateSettings(newFontSizeSp: Float, newIsDarkMode: Boolean) {
        this.fontSizeSp = newFontSizeSp
        this.isDarkMode = newIsDarkMode
        notifyDataSetChanged()
    }

    companion object {
        private const val VIEW_TYPE_USER = 1
        private const val VIEW_TYPE_AI = 2
        private val timeFormat = SimpleDateFormat("h:mm a", Locale.getDefault())
    }

    override fun getItemViewType(position: Int): Int {
        return when (messages[position].sender) {
            Sender.USER -> VIEW_TYPE_USER
            Sender.AI -> VIEW_TYPE_AI
        }
    }

    override fun onCreateViewHolder(parent: ViewGroup, viewType: Int): RecyclerView.ViewHolder {
        val inflater = LayoutInflater.from(parent.context)

        return if (viewType == VIEW_TYPE_USER) {
            val view = inflater.inflate(R.layout.item_chat_user, parent, false)
            UserMessageViewHolder(view)
        } else {
            val view = inflater.inflate(R.layout.item_chat_ai, parent, false)
            AiMessageViewHolder(view, activeStepByMsgId, onSpeakStep)
        }
    }

    override fun onBindViewHolder(holder: RecyclerView.ViewHolder, position: Int) {
        val message = messages[position]

        when (holder) {
            is UserMessageViewHolder -> holder.bind(message, fontSizeSp, isDarkMode)
            is AiMessageViewHolder -> holder.bind(message, fontSizeSp, isDarkMode)
        }
    }

    override fun getItemCount(): Int = messages.size

    class UserMessageViewHolder(itemView: View) : RecyclerView.ViewHolder(itemView) {
        private val tvMessage: TextView =
            itemView.findViewById(R.id.tvUserMessage)

        private val tvTimestamp: TextView =
            itemView.findViewById(R.id.tvUserTimestamp)

        fun bind(message: ChatMessage, fontSizeSp: Float, isDarkMode: Boolean) {
            tvMessage.text = message.text
            tvMessage.setTextSize(TypedValue.COMPLEX_UNIT_SP, fontSizeSp)
            tvTimestamp.text = timeFormat.format(Date(message.timestamp))
            tvTimestamp.setTextColor(
                Color.parseColor(if (isDarkMode) "#CBD5E1" else "#64748B")
            )
        }
    }

    class AiMessageViewHolder(
        itemView: View,
        private val activeStepByMsgId: MutableMap<String, Int>,
        private val onSpeakStep: ((String) -> Unit)?
    ) : RecyclerView.ViewHolder(itemView) {
        private val tvMessage: TextView = itemView.findViewById(R.id.tvAiMessage)
        private val tvTimestamp: TextView = itemView.findViewById(R.id.tvAiTimestamp)
        private val llMapActions: LinearLayout = itemView.findViewById(R.id.llMapActions)
        private val btnViewMap: Button = itemView.findViewById(R.id.btnViewMap)
        private val btnQrMap: Button = itemView.findViewById(R.id.btnQrMap)

        private val cardDirectionStepperContainer: View = itemView.findViewById(R.id.cardDirectionStepperContainer)
        private val layoutDirectionStepper: LinearLayout = itemView.findViewById(R.id.layoutDirectionStepper)
        private val tvRouteTitle: TextView = itemView.findViewById(R.id.tvRouteTitle)
        private val tvRouteMeta: TextView = itemView.findViewById(R.id.tvRouteMeta)
        private val tvStepCounter: TextView = itemView.findViewById(R.id.tvStepCounter)
        private val progressRouteSteps: ProgressBar = itemView.findViewById(R.id.progressRouteSteps)
        private val llDirectionNodes: LinearLayout = itemView.findViewById(R.id.llDirectionNodes)
        private val btnPrevStep: Button = itemView.findViewById(R.id.btnPrevStep)
        private val btnSpeakStep: Button = itemView.findViewById(R.id.btnSpeakStep)
        private val btnNextStep: Button = itemView.findViewById(R.id.btnNextStep)

        fun bind(message: ChatMessage, fontSizeSp: Float, isDarkMode: Boolean) {
            tvMessage.text = MarkdownTextFormatter.format(message.text)
            tvMessage.setTextSize(TypedValue.COMPLEX_UNIT_SP, fontSizeSp)
            tvTimestamp.text = timeFormat.format(Date(message.timestamp))

            val bubbleCard = tvMessage.parent as? MaterialCardView
            if (isDarkMode) {
                bubbleCard?.setCardBackgroundColor(Color.parseColor("#363D47"))
                bubbleCard?.strokeColor = Color.parseColor("#475569")
                tvMessage.setTextColor(Color.WHITE)
                tvTimestamp.setTextColor(Color.parseColor("#CBD5E1"))
            } else {
                bubbleCard?.setCardBackgroundColor(Color.WHITE)
                bubbleCard?.strokeColor = Color.parseColor("#E2E8F0")
                tvMessage.setTextColor(Color.parseColor("#1E293B"))
                tvTimestamp.setTextColor(Color.parseColor("#64748B"))
            }

            val steps = message.routeSteps
            if (!steps.isNullOrEmpty()) {
                cardDirectionStepperContainer.visibility = View.VISIBLE
                layoutDirectionStepper.visibility = View.VISIBLE
                renderStepper(message, steps)
            } else {
                cardDirectionStepperContainer.visibility = View.GONE
                layoutDirectionStepper.visibility = View.GONE
                llDirectionNodes.removeAllViews()
            }

            llMapActions.visibility = View.GONE
            btnViewMap.setOnClickListener(null)
            btnQrMap.setOnClickListener(null)

            if (message.roomId != null) {
                llMapActions.visibility = View.VISIBLE
                btnViewMap.setOnClickListener {
                    val context = itemView.context
                    val intent = Intent(context, InteractiveMapActivity::class.java).apply {
                        if (!message.startRoomName.isNullOrBlank()) {
                            putExtra("START_NAME", message.startRoomName)
                        }
                        putExtra("DESTINATION_NAME", message.roomName)
                    }
                    context.startActivity(intent)
                }
                btnQrMap.setOnClickListener {
                    MapShareQrHelper.showQrDialog(
                        context = itemView.context,
                        startName = message.startRoomName,
                        destinationName = message.roomName
                    )
                }
            }
        }

        private fun renderStepper(message: ChatMessage, steps: List<DirectionStep>) {
            val ctx = itemView.context
            val activeIdx = (activeStepByMsgId[message.id] ?: 0).coerceIn(0, steps.lastIndex)
            activeStepByMsgId[message.id] = activeIdx

            tvRouteTitle.text = message.routeTitle ?: "Step-by-Step Guide"
            val dist = message.totalDistanceMeters ?: 0
            val mins = message.estimatedMinutes ?: 1
            tvRouteMeta.text = "${dist}m • ~$mins min walk"
            tvStepCounter.text = "Step ${activeIdx + 1} of ${steps.size}"
            progressRouteSteps.progress = (((activeIdx + 1).toFloat() / steps.size) * 100).toInt()

            llDirectionNodes.removeAllViews()
            val inflater = LayoutInflater.from(ctx)
            val density = ctx.resources.displayMetrics.density

            steps.forEachIndexed { idx, step ->
                val nodeView = inflater.inflate(R.layout.item_direction_step_node, llDirectionNodes, false)
                val layoutNodeCard = nodeView.findViewById<MaterialCardView>(R.id.layoutNodeCard)
                val tvNodeCircle = nodeView.findViewById<TextView>(R.id.tvNodeCircle)
                val viewNodeLine = nodeView.findViewById<View>(R.id.viewNodeLine)
                val tvStepTitle = nodeView.findViewById<TextView>(R.id.tvStepTitle)
                val tvStepDistance = nodeView.findViewById<TextView>(R.id.tvStepDistance)
                val tvStepInstruction = nodeView.findViewById<TextView>(R.id.tvStepInstruction)
                val tvStepTapHint = nodeView.findViewById<TextView>(R.id.tvStepTapHint)
                val layoutActiveStepDetails = nodeView.findViewById<LinearLayout>(R.id.layoutActiveStepDetails)
                val ivStepPreview = nodeView.findViewById<ImageView>(R.id.ivStepPreview)
                val tvStepLandmark = nodeView.findViewById<TextView>(R.id.tvStepLandmark)
                val btnSpeakThisStep = nodeView.findViewById<TextView>(R.id.btnSpeakThisStep)

                val isActive = idx == activeIdx
                val isDone = idx < activeIdx
                val accent = StepPreviewHelper.stepAccentColor(step.type)

                tvNodeCircle.text = if (isDone) "✓" else step.stepNumber.toString()
                val circleColor = when {
                    isDone -> Color.parseColor("#10B981")
                    isActive -> accent
                    else -> Color.parseColor("#94A3B8")
                }
                tvNodeCircle.backgroundTintList = ColorStateList.valueOf(circleColor)

                layoutNodeCard.setCardBackgroundColor(
                    Color.parseColor(if (isActive) "#F0F9FF" else "#F8FAFC")
                )
                layoutNodeCard.strokeColor = if (isActive) accent else Color.parseColor("#E2E8F0")
                layoutNodeCard.strokeWidth = ((if (isActive) 1.6f else 1f) * density).toInt()

                viewNodeLine.visibility = if (idx == steps.lastIndex) View.INVISIBLE else View.VISIBLE
                viewNodeLine.setBackgroundColor(
                    if (isDone) Color.parseColor("#10B981") else Color.parseColor("#CBD5E1")
                )

                tvStepTitle.text = step.title
                tvStepDistance.text = if (step.distanceMeters > 0) "${step.distanceMeters}m" else "L${step.floor}"
                tvStepDistance.setTextColor(accent)
                tvStepInstruction.text = step.instruction

                if (isActive) {
                    layoutActiveStepDetails.visibility = View.VISIBLE
                    tvStepTapHint.visibility = View.GONE
                    ivStepPreview.setImageBitmap(StepPreviewHelper.loadOrRenderPreview(ctx, step))
                    tvStepLandmark.text = "📍 Landmark: ${step.landmark}"

                    ivStepPreview.setOnClickListener {
                        StepPreviewHelper.showFullPhotoDialog(ctx, step, steps.size, onSpeakStep)
                    }
                    btnSpeakThisStep.setOnClickListener {
                        onSpeakStep?.invoke(StepPreviewHelper.buildSpeechText(step, steps.size))
                    }
                } else {
                    layoutActiveStepDetails.visibility = View.GONE
                    tvStepTapHint.visibility = View.VISIBLE
                }

                nodeView.setOnClickListener {
                    activeStepByMsgId[message.id] = idx
                    renderStepper(message, steps)
                    onSpeakStep?.invoke(StepPreviewHelper.buildSpeechText(step, steps.size))
                }

                llDirectionNodes.addView(nodeView)
            }

            btnPrevStep.isEnabled = activeIdx > 0
            btnPrevStep.alpha = if (activeIdx > 0) 1.0f else 0.45f
            btnNextStep.text = if (activeIdx == steps.lastIndex) "✓ Arrived" else "Next →"

            btnPrevStep.setOnClickListener {
                if (activeIdx > 0) {
                    val newIdx = activeIdx - 1
                    activeStepByMsgId[message.id] = newIdx
                    renderStepper(message, steps)
                    onSpeakStep?.invoke(StepPreviewHelper.buildSpeechText(steps[newIdx], steps.size))
                }
            }

            btnSpeakStep.setOnClickListener {
                onSpeakStep?.invoke(StepPreviewHelper.buildSpeechText(steps[activeIdx], steps.size))
            }

            btnNextStep.setOnClickListener {
                if (activeIdx < steps.lastIndex) {
                    val newIdx = activeIdx + 1
                    activeStepByMsgId[message.id] = newIdx
                    renderStepper(message, steps)
                    onSpeakStep?.invoke(StepPreviewHelper.buildSpeechText(steps[newIdx], steps.size))
                } else {
                    onSpeakStep?.invoke("You have arrived at ${steps[activeIdx].title}.")
                }
            }
        }
    }
}
