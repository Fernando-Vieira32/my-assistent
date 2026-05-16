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
    it do
      expect(registry.schemas).to contain_exactly(
        hash_including(type: "function", function: hash_including(name: "echo")),
        hash_including(type: "function", function: hash_including(name: "exploder"))
      )
    end
  end

  describe "#names" do
    it { expect(registry.names).to contain_exactly("echo", "exploder") }
  end

  describe "#invoke" do
    context "with Hash arguments and string keys" do
      it { expect(registry.invoke("echo", { "msg" => "hi" })).to eq("echo: hi") }
    end

    context "with Hash arguments and symbol keys" do
      it { expect(registry.invoke("echo", { msg: "hi" })).to eq("echo: hi") }
    end

    context "with JSON string arguments" do
      it { expect(registry.invoke("echo", '{"msg":"hi"}')).to eq("echo: hi") }
    end

    context "with nil arguments on a tool that takes none" do
      subject(:registry) { described_class.new([no_args]) }

      let(:no_args) do
        Class.new(Tool) do
          tool_name "no_args"
          tool_description "no args"
          def call(**) = "ok"
        end
      end

      it { expect(registry.invoke("no_args", nil)).to eq("ok") }
    end

    context "when the tool name is unknown" do
      it { expect(registry.invoke("nope", {})).to eq("Error: unknown tool 'nope'.") }
    end

    context "when required arguments are missing" do
      it { expect(registry.invoke("echo", {})).to start_with("Error: invalid arguments for 'echo':") }
    end

    context "when the tool raises StandardError" do
      it { expect(registry.invoke("exploder", {})).to eq("Error executing 'exploder': StandardError: boom") }
    end
  end
end
