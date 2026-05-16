# Prepares assistant replies for the TTS engine.
# Single responsibility: take a free-form Markdown reply from the LLM
# and produce a string that sounds reasonable when read aloud — strip
# Markdown syntax characters that would be vocalized literally, drop
# emojis and other pictographs that TTS reads as their literal name
# ("party popper", "smiling face"), drop fenced code blocks (impossible
# to make sound natural), and truncate long answers to the first
# paragraph plus a closing marker pointing the user to the full text
# in the terminal.
class VoiceTextNormalizer
  DEFAULT_MAX_CHARS = 400
  OVERFLOW_TRAILER = "Resposta completa no terminal.".freeze

  # Emoji & pictograph ranges that TTS engines turn into ugly literal
  # vocalizations. Drop them entirely before sending to Piper.
  EMOJI_RE = Regexp.union(
    /[\u{1F600}-\u{1F64F}]/, # emoticons
    /[\u{1F300}-\u{1F5FF}]/, # misc symbols and pictographs
    /[\u{1F680}-\u{1F6FF}]/, # transport and map
    /[\u{1F1E0}-\u{1F1FF}]/, # regional indicator (flags)
    /[\u{2600}-\u{26FF}]/,   # misc symbols
    /[\u{2700}-\u{27BF}]/,   # dingbats
    /[\u{1F900}-\u{1F9FF}]/, # supplemental symbols and pictographs
    /[\u{1FA00}-\u{1FAFF}]/  # extended pictographs A & B
  )

  def initialize(max_chars: DEFAULT_MAX_CHARS)
    @max_chars = max_chars
  end

  def normalize(text)
    return "" if text.nil?

    truncate(strip_markdown(strip_emojis(text)))
  end

  private

  def strip_emojis(text)
    text.gsub(EMOJI_RE, " ")
  end

  def strip_markdown(text)
    cleaned = text.dup
    cleaned.gsub!(/\n*```[^`]*```\n*/m, " ")            # fenced code blocks (also swallow surrounding blank lines)
    cleaned.gsub!(/`([^`]+)`/, '\1')                    # inline code ticks
    cleaned.gsub!(/\*\*([^*]+)\*\*/, '\1')              # **bold**
    cleaned.gsub!(/(?<!\w)\*([^*]+)\*(?!\w)/, '\1')     # *italic*
    cleaned.gsub!(/__([^_]+)__/, '\1')                  # __bold__
    cleaned.gsub!(/(?<!\w)_([^_]+)_(?!\w)/, '\1')       # _italic_
    cleaned.gsub!(/~~([^~]+)~~/, '\1')                  # ~~strikethrough~~
    cleaned.gsub!(/^#+\s+/, "")                         # headings
    cleaned.gsub!(/^\s*>\s*/, "")                       # blockquote line markers
    cleaned.gsub!(/^\s*[-*+]\s+/, "")                   # bullet markers
    cleaned.gsub!(/^\s*\d+\.\s+/, "")                   # ordered list markers
    cleaned.gsub!(/\[([^\]]+)\]\([^)]+\)/, '\1')        # [text](url) → text
    cleaned.gsub!(/\*+/, "")                            # safety net: orphan asterisks the structured passes missed
    cleaned.gsub!(/~{2,}/, "")                          # safety net: orphan strikethrough markers
    cleaned.gsub!(/[ \t]+/, " ")
    cleaned.gsub!(/\n{3,}/, "\n\n")
    cleaned.strip
  end

  def truncate(text)
    return text if text.length <= @max_chars

    first_paragraph = text.split(/\n\s*\n/).first.to_s.strip
    first_paragraph = clamp_to_sentence(first_paragraph) if first_paragraph.length > @max_chars
    "#{first_paragraph} #{OVERFLOW_TRAILER}".strip
  end

  def clamp_to_sentence(text)
    clipped = text[0, @max_chars]
    # Prefer to end at a sentence boundary if one exists within the clip;
    # otherwise fall back to the last word boundary.
    if (last_sentence = clipped.rindex(/[.!?]\s/))
      clipped[0, last_sentence + 1]
    else
      clipped.sub(/\s\S*$/, "...")
    end
  end
end
