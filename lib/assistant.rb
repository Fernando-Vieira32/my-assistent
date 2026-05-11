require "json"

# Orchestrates one chat turn: send the user message to the model, run the
# tool-calling loop until the model returns plain text, and return that text.
# Single responsibility: chat-turn orchestration. Dependencies (client,
# registry, history) are injected so each can be replaced or stubbed.
class Assistant
  MAX_ITERATIONS = 5

  class TooManyIterationsError < StandardError; end

  def initialize(client:, registry:, history:, model: nil)
    @client = client
    @registry = registry
    @history = history
    @model = model
  end

  def chat(user_input, &on_delta)
    @history.push_user(user_input)

    MAX_ITERATIONS.times do
      round = stream_one_round(&on_delta)
      @history.push_assistant(content: round[:content], tool_calls: round[:tool_calls])

      return round[:content] if round[:tool_calls].empty?

      execute_tools(round[:tool_calls])
    end

    raise TooManyIterationsError, "Exceeded MAX_ITERATIONS=#{MAX_ITERATIONS}"
  end

  def reset
    @history.reset
  end

  private

  def stream_one_round
    content = +""
    tool_calls = []

    @client.chat(
      messages: @history.messages,
      tools: @registry.schemas,
      model: @model,
      stream: true
    ) do |chunk|
      msg = chunk["message"] || {}
      delta = msg["content"]
      if delta && !delta.empty?
        content << delta
        yield delta if block_given?
      end
      tool_calls.concat(msg["tool_calls"]) if msg["tool_calls"].is_a?(Array)
    end

    { content: content, tool_calls: tool_calls }
  end

  def execute_tools(tool_calls)
    tool_calls.each do |call|
      function = call["function"] || {}
      name = function["name"]
      args = function["arguments"]
      result = @registry.invoke(name, args)
      @history.push_tool_result(tool_name: name, content: result)
    end
  end
end
