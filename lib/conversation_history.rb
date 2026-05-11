require "monitor"

# Holds the in-memory list of chat messages for a session.
# Single responsibility: append/clear message records in the exact shape
# expected by the Ollama chat API, with thread-safe access so multiple
# frontends (text REPL + voice listener) can share one history without
# corrupting the underlying array. A future persistence layer (file, SQLite)
# can replace or wrap this class without touching the rest of the system.
class ConversationHistory
  def initialize
    @messages = []
    @monitor = Monitor.new
  end

  def messages
    @monitor.synchronize { @messages.map(&:dup) }
  end

  def push_user(content)
    @monitor.synchronize { @messages << { role: "user", content: content } }
  end

  def push_assistant(content:, tool_calls: nil)
    @monitor.synchronize do
      msg = { role: "assistant", content: content }
      msg[:tool_calls] = tool_calls if tool_calls && !tool_calls.empty?
      @messages << msg
    end
  end

  def push_tool_result(tool_name:, content:)
    @monitor.synchronize do
      @messages << { role: "tool", tool_name: tool_name, content: content }
    end
  end

  def reset
    @monitor.synchronize { @messages.clear }
  end
end
