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
    context "when the model emits plain text and no tool calls" do
      before do
        yield_chunks(
          [
            { "message" => { "content" => "Olá" } },
            { "message" => { "content" => "!", "tool_calls" => nil }, "done" => true }
          ]
        )
      end

      it { expect(assistant.chat("oi")).to eq("Olá!") }

      describe "history after the call" do
        before { assistant.chat("oi") }

        it do
          expect(history.messages).to eq(
            [
              { role: "user", content: "oi" },
              { role: "assistant", content: "Olá!" }
            ]
          )
        end
      end
    end

    context "when the model streams content deltas" do
      let(:collected) { [] }

      before do
        yield_chunks(
          [
            { "message" => { "content" => "a" } },
            { "message" => { "content" => "b" }, "done" => true }
          ]
        )
        assistant.chat("hi") { |delta| collected << delta }
      end

      it { expect(collected).to eq(%w[a b]) }
    end

    context "when the model calls a tool and then emits plain text" do
      let(:tool_call) { { "function" => { "name" => "open_browser", "arguments" => {} } } }
      let(:rounds) do
        [
          [{ "message" => { "content" => "", "tool_calls" => [tool_call] }, "done" => true }],
          [{ "message" => { "content" => "Pronto!" }, "done" => true }]
        ]
      end

      before do
        allow(client).to receive(:chat) do |**_kwargs, &block|
          rounds.shift.each { |c| block.call(c) }
        end
        allow(registry).to receive(:invoke).with("open_browser", {}).and_return("Browser opened successfully.")
      end

      it { expect(assistant.chat("abra")).to eq("Pronto!") }

      describe "history after the call" do
        before { assistant.chat("abra") }

        it { expect(history.messages.map { |m| m[:role] }).to eq(%w[user assistant tool assistant]) }

        it do
          expect(history.messages[2]).to eq(
            role: "tool", tool_name: "open_browser", content: "Browser opened successfully."
          )
        end
      end
    end

    context "when the model keeps calling tools beyond MAX_ITERATIONS" do
      let(:tool_call) { { "function" => { "name" => "x", "arguments" => {} } } }

      before do
        allow(client).to receive(:chat) do |**_kwargs, &block|
          block.call("message" => { "content" => "", "tool_calls" => [tool_call] }, "done" => true)
        end
        allow(registry).to receive(:invoke).and_return("ok")
      end

      it { expect { assistant.chat("loop") }.to raise_error(Assistant::TooManyIterationsError) }
    end
  end

  describe "#reset" do
    before do
      history.push_user("hi")
      assistant.reset
    end

    it { expect(history.messages).to eq([]) }
  end
end
