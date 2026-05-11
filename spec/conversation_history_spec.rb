RSpec.describe ConversationHistory do
  subject(:history) { described_class.new }

  it "starts empty" do
    expect(history.messages).to eq([])
  end

  it "appends a user message" do
    history.push_user("hello")
    expect(history.messages).to eq([{ role: "user", content: "hello" }])
  end

  it "appends an assistant message without tool_calls" do
    history.push_assistant(content: "hi")
    expect(history.messages).to eq([{ role: "assistant", content: "hi" }])
  end

  it "appends an assistant message with tool_calls" do
    calls = [{ "function" => { "name" => "x", "arguments" => {} } }]
    history.push_assistant(content: "", tool_calls: calls)
    expect(history.messages.last).to eq(role: "assistant", content: "", tool_calls: calls)
  end

  it "omits tool_calls key when empty array passed" do
    history.push_assistant(content: "hi", tool_calls: [])
    expect(history.messages.last).to eq(role: "assistant", content: "hi")
  end

  it "appends a tool result" do
    history.push_tool_result(tool_name: "open_browser", content: "ok")
    expect(history.messages).to eq([{ role: "tool", tool_name: "open_browser", content: "ok" }])
  end

  it "resets the history" do
    history.push_user("hi")
    history.reset
    expect(history.messages).to eq([])
  end

  it "returns a defensive copy from #messages" do
    history.push_user("hi")
    history.messages << { role: "user", content: "tampered" }
    expect(history.messages.size).to eq(1)
  end

  describe "thread safety" do
    it "preserves every push when many threads write concurrently" do
      threads = Array.new(50) do |i|
        Thread.new { history.push_user("msg-#{i}") }
      end
      threads.each(&:join)

      expect(history.messages.size).to eq(50)
      contents = history.messages.map { |m| m[:content] }.sort
      expect(contents).to eq(Array.new(50) { |i| "msg-#{i}" }.sort)
    end

    it "serializes mixed push/reset operations without corruption" do
      writer = Thread.new do
        100.times { |i| history.push_user("w-#{i}") }
      end
      resetter = Thread.new do
        10.times do
          history.reset
          Thread.pass
        end
      end
      reader = Thread.new do
        50.times do
          history.messages
          Thread.pass
        end
      end

      [writer, resetter, reader].each(&:join)

      expect(history.messages).to all include(:role, :content)
    end
  end
end
