RSpec.describe ConversationHistory do
  subject(:history) { described_class.new }

  describe "#messages" do
    context "when freshly constructed" do
      it { expect(history.messages).to eq([]) }
    end

    context "when caller mutates the returned array" do
      before do
        history.push_user("hi")
        history.messages << { role: "user", content: "tampered" }
      end

      it { expect(history.messages.size).to eq(1) }
    end
  end

  describe "#push_user" do
    before { history.push_user("hello") }

    it { expect(history.messages).to eq([{ role: "user", content: "hello" }]) }
  end

  describe "#push_assistant" do
    context "without tool_calls" do
      before { history.push_assistant(content: "hi") }

      it { expect(history.messages).to eq([{ role: "assistant", content: "hi" }]) }
    end

    context "with non-empty tool_calls" do
      let(:calls) { [{ "function" => { "name" => "x", "arguments" => {} } }] }

      before { history.push_assistant(content: "", tool_calls: calls) }

      it { expect(history.messages.last).to eq(role: "assistant", content: "", tool_calls: calls) }
    end

    context "with an empty tool_calls array" do
      before { history.push_assistant(content: "hi", tool_calls: []) }

      it { expect(history.messages.last).to eq(role: "assistant", content: "hi") }
    end
  end

  describe "#push_tool_result" do
    before { history.push_tool_result(tool_name: "open_browser", content: "ok") }

    it { expect(history.messages).to eq([{ role: "tool", tool_name: "open_browser", content: "ok" }]) }
  end

  describe "#reset" do
    before do
      history.push_user("hi")
      history.reset
    end

    it { expect(history.messages).to eq([]) }
  end

  describe "thread safety" do
    context "when 50 threads push concurrently" do
      before do
        threads = Array.new(50) { |i| Thread.new { history.push_user("msg-#{i}") } }
        threads.each(&:join)
      end

      it { expect(history.messages.size).to eq(50) }

      it do
        contents = history.messages.map { |m| m[:content] }.sort
        expect(contents).to eq(Array.new(50) { |i| "msg-#{i}" }.sort)
      end
    end

    context "when push, reset, and read run concurrently" do
      before do
        writer = Thread.new { 100.times { |i| history.push_user("w-#{i}") } }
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
      end

      it { expect(history.messages).to all include(:role, :content) }
    end
  end
end
