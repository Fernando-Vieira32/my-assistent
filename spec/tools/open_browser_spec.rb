require_relative "../../tools/open_browser"

RSpec.describe OpenBrowser do
  subject(:tool) { described_class.new }

  it "exposes a schema with no required parameters" do
    schema = described_class.to_ollama_schema
    expect(schema.dig(:function, :name)).to eq("open_browser")
    expect(schema.dig(:function, :parameters, :required)).to eq([])
  end

  it "spawns `xdg-open about:blank` and detaches the process" do
    expect(Process).to receive(:spawn)
      .with("xdg-open", "about:blank", hash_including(out: "/dev/null", err: "/dev/null"))
      .and_return(12_345)
    expect(Process).to receive(:detach).with(12_345)

    expect(tool.call).to eq("Browser opened successfully.")
  end

  it "returns an error string when spawn raises" do
    allow(Process).to receive(:spawn).and_raise(Errno::ENOENT.new("xdg-open"))
    expect(tool.call).to start_with("Failed to open browser:")
  end
end
