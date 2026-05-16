require_relative "../../tools/update_ubuntu"

RSpec.describe UpdateUbuntu do
  subject(:tool) { described_class.new }

  def stub_status(success:, exitstatus: success ? 0 : 1)
    instance_double(Process::Status, success?: success, exitstatus: exitstatus)
  end

  describe ".to_ollama_schema" do
    subject(:schema) { described_class.to_ollama_schema }

    it { expect(schema.dig(:function, :name)).to eq("update_ubuntu") }
    it { expect(schema.dig(:function, :parameters, :required)).to eq([]) }
  end

  describe "#call" do
    context "when SUDO_PASSWORD is missing" do
      around do |example|
        previous = ENV.delete("SUDO_PASSWORD")
        example.run
      ensure
        ENV["SUDO_PASSWORD"] = previous if previous
      end

      before { allow(Open3).to receive(:capture2e) }

      it { expect(tool.call).to eq("Error: SUDO_PASSWORD not configured in .env.") }

      describe "side effects" do
        before { tool.call }

        it { expect(Open3).not_to have_received(:capture2e) }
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

      it { expect(tool.call).to eq("Error: SUDO_PASSWORD not configured in .env.") }
    end

    context "when SUDO_PASSWORD is set and apt succeeds" do
      around do |example|
        previous = ENV.fetch("SUDO_PASSWORD", nil)
        ENV["SUDO_PASSWORD"] = "secret"
        example.run
      ensure
        ENV["SUDO_PASSWORD"] = previous
      end

      before do
        allow(Open3).to receive(:capture2e).with(
          { "LC_ALL" => "C" },
          "sudo", "-S", "-p", "", "apt", "update",
          stdin_data: "secret\n"
        ).and_return(["Hit:1 http://archive.ubuntu.com\n", stub_status(success: true)])
      end

      it { expect(tool.call).to start_with("Update completed.") }
      it { expect(tool.call).to include("Hit:1") }
      it { expect(tool.call).not_to include("secret") }
    end

    context "when SUDO_PASSWORD is set and apt fails" do
      around do |example|
        previous = ENV.fetch("SUDO_PASSWORD", nil)
        ENV["SUDO_PASSWORD"] = "secret"
        example.run
      ensure
        ENV["SUDO_PASSWORD"] = previous
      end

      before do
        allow(Open3).to receive(:capture2e).and_return(
          ["E: Could not get lock\n", stub_status(success: false, exitstatus: 100)]
        )
      end

      it { expect(tool.call).to start_with("Update failed (exit 100).") }
      it { expect(tool.call).to include("Could not get lock") }
    end
  end
end
