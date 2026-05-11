# Terminal output formatting for voice-channel events.
# Single responsibility: emit the transcript / reply / notice lines
# that mirror a voice turn to the user's terminal with consistent
# prefixes. Lives in one place so REPL and VoiceListener never
# duplicate the format strings.
class VoiceMirror
  USER_PREFIX = "🎙 você: ".freeze
  ASSISTANT_PREFIX = "🔊 jarvis: ".freeze
  NOTICE_PREFIX = "[voz] ".freeze
  ERROR_PREFIX = "[voz erro] ".freeze

  def initialize(output: $stdout)
    @output = output
  end

  def user(text)
    write("#{USER_PREFIX}#{text}")
  end

  def assistant(text)
    write("#{ASSISTANT_PREFIX}#{text}")
  end

  def ready(details)
    summary = "wake=#{details["wake"]} stt=#{details["stt"]} tts=#{details["tts"]}"
    write("#{NOTICE_PREFIX}pronto — #{summary}")
  end

  def error(message)
    write("#{ERROR_PREFIX}#{message}")
  end

  def unavailable(reason)
    write("[voz indisponível: #{reason}. Modo texto ativo.]")
  end

  private

  def write(line)
    @output.puts(line)
    @output.flush
  end
end
