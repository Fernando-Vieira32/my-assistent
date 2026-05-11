RSpec.describe ToolRegistry do
  subject(:registry) { described_class.new([echo_tool, exploder_tool]) }

  let(:echo_tool) do
    Class.new(Tool) do
      tool_name "echo"
      tool_description "Echoes its argument"
      tool_parameters(
        type: "object",
        properties: { msg: { type: "string" } },
        required: ["msg"]
      )

      def call(msg:)
        "echo: #{msg}"
      end
    end
  end

  let(:exploder_tool) do
    Class.new(Tool) do
      tool_name "exploder"
      tool_description "Always raises"
      def call(**)
        raise StandardError, "boom"
      end
    end
  end

  describe "#schemas" do
    it "returns the Ollama-shaped function schema for each tool" do
      expect(registry.schemas).to contain_exactly(
        hash_including(type: "function", function: hash_including(name: "echo")),
        hash_including(type: "function", function: hash_including(name: "exploder"))
      )
    end
  end

  describe "#names" do
    it "lists all registered tool names" do
      expect(registry.names).to contain_exactly("echo", "exploder")
    end
  end

  describe "#invoke" do
    it "calls a tool with Hash arguments and string keys" do
      expect(registry.invoke("echo", { "msg" => "hi" })).to eq("echo: hi")
    end

    it "calls a tool with Hash arguments and symbol keys" do
      expect(registry.invoke("echo", { msg: "hi" })).to eq("echo: hi")
    end

    it "calls a tool with JSON string arguments" do
      expect(registry.invoke("echo", '{"msg":"hi"}')).to eq("echo: hi")
    end

    it "calls a tool with nil arguments when the tool takes none" do
      no_args = Class.new(Tool) do
        tool_name "no_args"
        tool_description "no args"
        def call(**) = "ok"
      end
      registry = described_class.new([no_args])
      expect(registry.invoke("no_args", nil)).to eq("ok")
    end

    it "returns an error string for unknown tools" do
      expect(registry.invoke("nope", {})).to eq("Error: unknown tool 'nope'.")
    end

    it "returns an error string when required arguments are missing" do
      expect(registry.invoke("echo", {})).to start_with("Error: invalid arguments for 'echo':")
    end

    it "returns an error string when the tool raises StandardError" do
      expect(registry.invoke("exploder", {})).to eq("Error executing 'exploder': StandardError: boom")
    end
  end
end
