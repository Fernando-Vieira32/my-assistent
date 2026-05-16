require "monitor"
require "voice_text_normalizer"

# Orchestrates one voice turn per wake event.
# Single responsibility: consume events from the VoiceWorker, drive
# the turn (transcript → Assistant#chat → VoiceWorker#speak), acquire
# TurnLock so the text REPL and voice never race on the conversation,
# and forward visible events to VoiceMirror. The TTS-bound reply is
# passed through a VoiceTextNormalizer so Markdown syntax characters
# never reach Piper as literal vocalization.
class VoiceListener
  STATE_IDLE = :idle
  STATE_THINKING = :thinking
  STATE_SPEAKING = :speaking

  def initialize(worker:, assistant:, mirror:, lock:, normalizer: VoiceTextNormalizer.new)
    @worker = worker
    @assistant = assistant
    @mirror = mirror
    @lock = lock
    @normalizer = normalizer
    @thread = nil
    @state = STATE_IDLE
    @state_mutex = Mutex.new
    @tts_available = false
  end

  def start
    @worker.start
    @thread = Thread.new { run_loop }
    @thread.report_on_exception = false
  end

  def shutdown
    @worker.shutdown
    @thread&.join(2)
  end

  def state
    @state_mutex.synchronize { @state }
  end

  def handle_event(evt)
    case evt["event"]
    when "ready"
      @tts_available = evt["tts"] != "unavailable"
      @mirror.ready(evt)
    when "transcript"
      handle_transcript(evt)
    when "error"
      @mirror.error("#{evt["phase"]}: #{evt["message"]}")
    when "speaking_start"
      update_state(STATE_SPEAKING)
    when "speaking_end"
      update_state(STATE_IDLE)
    end
  end

  private

  def run_loop
    @worker.each_event { |evt| handle_event(evt) }
  rescue StandardError => e
    @mirror.error("listener: #{e.class}: #{e.message}")
  end

  def handle_transcript(evt)
    text = evt["text"].to_s
    return if text.strip.empty?

    @mirror.user(text)
    update_state(STATE_THINKING)
    reply = drive_assistant(text)
    speak_reply(reply)
  rescue StandardError => e
    @mirror.error("chat: #{e.class}: #{e.message}")
    update_state(STATE_IDLE)
  end

  def drive_assistant(text)
    reply = +""
    @lock.synchronize do
      @assistant.chat(text) { |delta| reply << delta }
    end
    @mirror.assistant(reply.strip) unless reply.strip.empty?
    reply.strip
  end

  def speak_reply(reply)
    return if reply.empty?

    unless @tts_available
      update_state(STATE_IDLE)
      return
    end

    spoken = @normalizer.normalize(reply)
    @worker.speak(spoken) unless spoken.empty?
  end

  def update_state(new_state)
    @state_mutex.synchronize { @state = new_state }
  end
end
