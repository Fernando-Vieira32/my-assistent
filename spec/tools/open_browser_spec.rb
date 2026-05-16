require_relative "../../tools/open_browser"

RSpec.describe OpenBrowser do
  subject(:tool) { described_class.new }

  describe ".to_ollama_schema" do
    subject(:schema) { described_class.to_ollama_schema }

    it { expect(schema.dig(:function, :name)).to eq("open_browser") }
    it { expect(schema.dig(:function, :parameters, :required)).to eq([]) }
  end

  describe "#call" do
    context "when xdg-open spawns successfully" do
      before do
        allow(Process).to receive(:spawn)
          .with("xdg-open", "about:blank", hash_including(out: "/dev/null", err: "/dev/null"))
          .and_return(12_345)
        allow(Process).to receive(:detach).with(12_345)
      end

      it { expect(tool.call).to eq("Browser opened successfully.") }

      describe "side effects" do
        before { tool.call }

        it do
          expect(Process).to have_received(:spawn).with(
            "xdg-open", "about:blank", hash_including(out: "/dev/null", err: "/dev/null")
          )
        end

        it { expect(Process).to have_received(:detach).with(12_345) }
      end
    end

    context "when xdg-open is missing" do
      before { allow(Process).to receive(:spawn).and_raise(Errno::ENOENT.new("xdg-open")) }

      it { expect(tool.call).to start_with("Failed to open browser:") }
    end
  end
end
