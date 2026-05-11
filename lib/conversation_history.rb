# Holds the in-memory list of chat messages for a session.
# Single responsibility: append/clear message records in the exact shape
# expected by the Ollama chat API. A future persistence layer (file, SQLite)
# can replace or wrap this class without touching the rest of the system.
class ConversationHistory
  def initialize
    @messages = []
  end

  def messages
    @messages.map(&:dup)
  end

  def push_user(content)
    @messages << { role: "user", content: content }
  end

  def push_assistant(content:, tool_calls: nil)
    msg = { role: "assistant", content: content }
    msg[:tool_calls] = tool_calls if tool_calls && !tool_calls.empty?
    @messages << msg
  end

  def push_tool_result(tool_name:, content:)
    @messages << { role: "tool", tool_name: tool_name, content: content }
  end

  def reset
    @messages.clear
  end
end
