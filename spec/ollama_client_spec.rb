require "json"

RSpec.describe OllamaClient do
  subject(:client) do
    described_class.new(base_url: url, model: "test-model", read_timeout: 5)
  end

  let(:url) { "http://localhost:11434" }
  let(:endpoint) { "#{url}/api/chat" }

  describe "#chat (stream)" do
    context "with three NDJSON chunks returned by the server" do
      let(:chunks) { [] }
      let(:body) do
        lines = [
          { message: { content: "Olá" }, done: false }.to_json,
          { message: { content: " mundo" }, done: false }.to_json,
          { message: { content: "" }, done: true }.to_json
        ]
        "#{lines.join("\n")}\n"
      end

      before do
        stub_request(:post, endpoint)
          .with(headers: { "Content-Type" => "application/json" })
          .to_return(status: 200, body: body)
        client.chat(messages: [{ role: "user", content: "hi" }], tools: []) { |c| chunks << c }
      end

      it { expect(chunks.size).to eq(3) }
      it { expect(chunks[0].dig("message", "content")).to eq("Olá") }
      it { expect(chunks[2]["done"]).to be(true) }
    end

    context "when tools is non-empty" do
      let(:tools_schema) { [{ type: "function", function: { name: "x" } }] }

      before do
        stub_request(:post, endpoint)
          .with(body: hash_including("tools" => array_including(hash_including("function"))))
          .to_return(status: 200, body: "#{{ message: { content: "ok" }, done: true }.to_json}\n")
        client.chat(messages: [], tools: tools_schema) { |_| }
      end

      it { expect(WebMock).to have_requested(:post, endpoint) }
    end

    context "when tools is empty" do
      before do
        stub_request(:post, endpoint).to_return(
          status: 200,
          body: "#{{ message: { content: "ok" }, done: true }.to_json}\n"
        )
        client.chat(messages: [], tools: []) { |_| }
      end

      it do
        expect(WebMock).to(have_requested(:post, endpoint)
          .with { |req| !JSON.parse(req.body).key?("tools") })
      end
    end

    context "when the server returns 500" do
      before { stub_request(:post, endpoint).to_return(status: 500, body: "boom") }

      it do
        expect { client.chat(messages: [], tools: []) { |_| } }.to raise_error(/Ollama HTTP 500/)
      end
    end

    context "when a chunk carries tool_calls" do
      let(:chunks) { [] }
      let(:payload) do
        {
          message: {
            content: "",
            tool_calls: [{ function: { name: "open_browser", arguments: {} } }]
          },
          done: true
        }
      end

      before do
        stub_request(:post, endpoint).to_return(status: 200, body: "#{payload.to_json}\n")
        client.chat(messages: [], tools: []) { |c| chunks << c }
      end

      it { expect(chunks.first.dig("message", "tool_calls", 0, "function", "name")).to eq("open_browser") }
    end
  end

  describe "#chat (non-stream)" do
    subject(:response) { client.chat(messages: [], tools: [], stream: false) }

    before do
      stub_request(:post, endpoint)
        .with(body: hash_including("stream" => false))
        .to_return(status: 200, body: { message: { content: "ok" } }.to_json)
    end

    it { expect(response.dig("message", "content")).to eq("ok") }
  end

  describe "configuration" do
    context "with an explicit model override per call" do
      before do
        stub_request(:post, endpoint)
          .with(body: hash_including("model" => "other-model"))
          .to_return(status: 200, body: "#{{ message: { content: "ok" }, done: true }.to_json}\n")
        client.chat(messages: [], tools: [], model: "other-model") { |_| }
      end

      it { expect(WebMock).to have_requested(:post, endpoint) }
    end
  end
end
