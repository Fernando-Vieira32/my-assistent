# Prepares assistant replies for the TTS engine.
# Single responsibility: take a free-form Markdown reply from the LLM
# and produce a string that sounds reasonable when read aloud — strip
# Markdown syntax characters that would be vocalized literally, drop
# fenced code blocks (impossible to make sound natural), and truncate
# long answers to the first paragraph plus a closing marker pointing
# the user to the full text in the terminal.
class VoiceTextNormalizer
  DEFAULT_MAX_CHARS = 400
  OVERFLOW_TRAILER = "Resposta completa no terminal.".freeze

  def initialize(max_chars: DEFAULT_MAX_CHARS)
    @max_chars = max_chars
  end

  def normalize(text)
    return "" if text.nil?

    truncate(strip_markdown(text))
  end

  private

  def strip_markdown(text)
    cleaned = text.dup
    cleaned.gsub!(/\n*```[^`]*```\n*/m, " ")            # fenced code blocks (also swallow surrounding blank lines)
    cleaned.gsub!(/`([^`]+)`/, '\1')                    # inline code ticks
    cleaned.gsub!(/\*\*([^*]+)\*\*/, '\1')              # **bold**
    cleaned.gsub!(/(?<!\w)\*([^*]+)\*(?!\w)/, '\1')     # *italic*
    cleaned.gsub!(/__([^_]+)__/, '\1')                  # __bold__
    cleaned.gsub!(/(?<!\w)_([^_]+)_(?!\w)/, '\1')       # _italic_
    cleaned.gsub!(/^#+\s+/, "")                         # headings
    cleaned.gsub!(/^\s*[-*+]\s+/, "")                   # bullet markers
    cleaned.gsub!(/^\s*\d+\.\s+/, "")                   # ordered list markers
    cleaned.gsub!(/\[([^\]]+)\]\([^)]+\)/, '\1')        # [text](url) → text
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
