require "date"

# Tool: returns the current local date as day, month name, and year.
# Single responsibility: read `Date.today` and produce a pt-BR string
# the model can echo back to the user. Month names are spelled out in
# Portuguese so a TTS engine reads them naturally.
class CurrentDate < Tool
  MONTH_NAMES = %w[
    janeiro fevereiro março abril maio junho
    julho agosto setembro outubro novembro dezembro
  ].freeze

  tool_name "current_date"
  tool_description "Returns the current local date as day, month name, and year in Brazilian Portuguese. " \
                   "Use when the user asks what day, date, or month it is."

  def call(**)
    today = Date.today
    "Hoje é #{today.day} de #{MONTH_NAMES[today.month - 1]} de #{today.year}."
  end
end
