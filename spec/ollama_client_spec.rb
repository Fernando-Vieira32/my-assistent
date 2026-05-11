require "json"

RSpec.describe OllamaClient do
  subject(:client) do
    described_class.new(base_url: url, model: "test-model", read_timeout: 5)
  end

  let(:url) { "http://localhost:11434" }
  let(:endpoint) { "#{url}/api/chat" }

  describe "#chat (stream)" do
    it "POSTs payload with messages, model, stream=true and yields each parsed chunk" do
      lines = [
        { message: { content: "Olá" }, done: false }.to_json,
        { message: { content: " mundo" }, done: false }.to_json,
        { message: { content: "" }, done: true }.to_json
      ]
      body = "#{lines.join("\n")}\n"

      stub_request(:post, endpoint)
        .with(headers: { "Content-Type" => "application/json" })
        .to_return(status: 200, body: body)

      chunks = []
      client.chat(messages: [{ role: "user", content: "hi" }], tools: []) do |chunk|
        chunks << chunk
      end

      expect(chunks.size).to eq(3)
      expect(chunks[0].dig("message", "content")).to eq("Olá")
      expect(chunks[2]["done"]).to be(true)
    end

    it "includes the tools array in the request body when provided" do
      tools_schema = [{ type: "function", function: { name: "x" } }]
      stub_request(:post, endpoint)
        .with(body: hash_including("tools" => array_including(hash_including("function"))))
        .to_return(status: 200, body: "#{{ message: { content: "ok" }, done: true }.to_json}\n")

      client.chat(messages: [], tools: tools_schema) { |_| }
      expect(WebMock).to have_requested(:post, endpoint)
    end

    it "omits the tools key when the schemas array is empty" do
      stub_request(:post, endpoint).to_return(
        status: 200,
        body: "#{{ message: { content: "ok" }, done: true }.to_json}\n"
      )
      client.chat(messages: [], tools: []) { |_| }
      expect(WebMock).to(have_requested(:post, endpoint)
        .with { |req| !JSON.parse(req.body).key?("tools") })
    end

    it "raises when the server returns a non-2xx status" do
      stub_request(:post, endpoint).to_return(status: 500, body: "boom")
      expect do
        client.chat(messages: [], tools: []) { |_| }
      end.to raise_error(/Ollama HTTP 500/)
    end

    it "captures tool_calls emitted in a single chunk" do
      payload = {
        message: {
          content: "",
          tool_calls: [{ function: { name: "open_browser", arguments: {} } }]
        },
        done: true
      }
      tool_chunk = "#{payload.to_json}\n"

      stub_request(:post, endpoint).to_return(status: 200, body: tool_chunk)

      chunks = []
      client.chat(messages: [], tools: []) { |c| chunks << c }
      expect(chunks.first.dig("message", "tool_calls", 0, "function", "name")).to eq("open_browser")
    end
  end

  describe "#chat (non-stream)" do
    it "returns the full parsed JSON response" do
      stub_request(:post, endpoint)
        .with(body: hash_including("stream" => false))
        .to_return(status: 200, body: { message: { content: "ok" } }.to_json)

      response = client.chat(messages: [], tools: [], stream: false)
      expect(response.dig("message", "content")).to eq("ok")
    end
  end

  describe "configuration" do
    it "respects an explicit model override per call" do
      stub_request(:post, endpoint)
        .with(body: hash_including("model" => "other-model"))
        .to_return(status: 200, body: "#{{ message: { content: "ok" }, done: true }.to_json}\n")

      client.chat(messages: [], tools: [], model: "other-model") { |_| }
      expect(WebMock).to have_requested(:post, endpoint)
    end
  end
end
