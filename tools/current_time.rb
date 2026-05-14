# Tool: returns the current local time as hour, minute, second.
# Single responsibility: read `Time.now` and produce a pt-BR string the
# model can echo back to the user. Takes no arguments; numbers are
# rendered without zero-padding so a TTS engine reads "sete" instead
# of "zero sete" for single-digit seconds.
class CurrentTime < Tool
  tool_name "current_time"
  tool_description "Returns the current local time of day as hour, minute, and second. " \
                   "Use when the user asks what time it is."

  def call(**)
    now = Time.now
    "São #{now.hour} horas, #{now.min} minutos e #{now.sec} segundos."
  end
end
