require_relative "../../tools/update_ubuntu"

RSpec.describe UpdateUbuntu do
  subject(:tool) { described_class.new }

  def stub_status(success:, exitstatus: success ? 0 : 1)
    instance_double(Process::Status, success?: success, exitstatus: exitstatus)
  end

  it "exposes a schema with no required parameters" do
    schema = described_class.to_ollama_schema
    expect(schema.dig(:function, :name)).to eq("update_ubuntu")
    expect(schema.dig(:function, :parameters, :required)).to eq([])
  end

  context "when SUDO_PASSWORD is missing" do
    around do |example|
      previous = ENV.delete("SUDO_PASSWORD")
      example.run
    ensure
      ENV["SUDO_PASSWORD"] = previous if previous
    end

    it "returns an error string without executing sudo" do
      expect(Open3).not_to receive(:capture2e)
      expect(tool.call).to eq("Error: SUDO_PASSWORD not configured in .env.")
    end
  end

  context "when SUDO_PASSWORD is empty" do
    around do |example|
      previous = ENV.fetch("SUDO_PASSWORD", nil)
      ENV["SUDO_PASSWORD"] = ""
      example.run
    ensure
      ENV["SUDO_PASSWORD"] = previous
    end

    it "returns an error string" do
      expect(tool.call).to eq("Error: SUDO_PASSWORD not configured in .env.")
    end
  end

  context "when SUDO_PASSWORD is set" do
    around do |example|
      previous = ENV.fetch("SUDO_PASSWORD", nil)
      ENV["SUDO_PASSWORD"] = "secret"
      example.run
    ensure
      ENV["SUDO_PASSWORD"] = previous
    end

    it "feeds the password via stdin (never via argv) and returns success output" do
      expect(Open3).to receive(:capture2e).with(
        { "LC_ALL" => "C" },
        "sudo", "-S", "-p", "", "apt", "update",
        stdin_data: "secret\n"
      ).and_return(["Hit:1 http://archive.ubuntu.com\n", stub_status(success: true)])

      result = tool.call
      expect(result).to start_with("Update completed.")
      expect(result).to include("Hit:1")
      expect(result).not_to include("secret")
    end

    it "reports a failure when apt returns a non-zero exit status" do
      expect(Open3).to receive(:capture2e).and_return(
        ["E: Could not get lock\n", stub_status(success: false, exitstatus: 100)]
      )
      result = tool.call
      expect(result).to start_with("Update failed (exit 100).")
      expect(result).to include("Could not get lock")
    end
  end
end
