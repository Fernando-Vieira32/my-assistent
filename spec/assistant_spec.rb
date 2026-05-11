RSpec.describe Assistant do
  subject(:assistant) do
    described_class.new(client: client, registry: registry, history: history)
  end

  let(:history) { ConversationHistory.new }
  let(:client) { instance_double(OllamaClient) }
  let(:registry) { instance_double(ToolRegistry, schemas: []) }

  def yield_chunks(chunks)
    allow(client).to receive(:chat) do |**_kwargs, &block|
      chunks.each { |c| block.call(c) }
    end
  end

  describe "#chat" do
    it "returns assistant content and records messages when no tools are called" do
      yield_chunks([
                     { "message" => { "content" => "Olá" } },
                     { "message" => { "content" => "!", "tool_calls" => nil }, "done" => true }
                   ])

      result = assistant.chat("oi")

      expect(result).to eq("Olá!")
      expect(history.messages).to eq([
                                       { role: "user", content: "oi" },
                                       { role: "assistant", content: "Olá!" }
                                     ])
    end

    it "streams content deltas to the provided block" do
      yield_chunks([
                     { "message" => { "content" => "a" } },
                     { "message" => { "content" => "b" }, "done" => true }
                   ])

      collected = []
      assistant.chat("hi") { |delta| collected << delta }
      expect(collected).to eq(%w[a b])
    end

    it "invokes tools then continues until the model emits plain text" do
      tool_call = { "function" => { "name" => "open_browser", "arguments" => {} } }
      rounds = [
        [{ "message" => { "content" => "", "tool_calls" => [tool_call] }, "done" => true }],
        [{ "message" => { "content" => "Pronto!" }, "done" => true }]
      ]
      allow(client).to receive(:chat) do |**_kwargs, &block|
        rounds.shift.each { |c| block.call(c) }
      end
      allow(registry).to receive(:invoke).with("open_browser", {}).and_return("Browser opened successfully.")

      expect(assistant.chat("abra")).to eq("Pronto!")
      expect(history.messages.map { |m| m[:role] }).to eq(%w[user assistant tool assistant])
      expect(history.messages[2]).to eq(role: "tool", tool_name: "open_browser",
                                        content: "Browser opened successfully.")
    end

    it "raises TooManyIterationsError when the model keeps calling tools" do
      tool_call = { "function" => { "name" => "x", "arguments" => {} } }
      allow(client).to receive(:chat) do |**_kwargs, &block|
        block.call("message" => { "content" => "", "tool_calls" => [tool_call] }, "done" => true)
      end
      allow(registry).to receive(:invoke).and_return("ok")

      expect { assistant.chat("loop") }.to raise_error(Assistant::TooManyIterationsError)
    end
  end

  describe "#reset" do
    it "clears the conversation history" do
      history.push_user("hi")
      assistant.reset
      expect(history.messages).to eq([])
    end
  end
end
