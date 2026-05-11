require_relative "../../tools/format_code"

RSpec.describe FormatCode do
  let(:env) { { "LC_ALL" => "C" } }
  let(:argv) { ["bundle", "exec", "rubocop", "-A"] }
  let(:status_success) { instance_double(Process::Status, success?: true, exitstatus: 0) }
  let(:status_failure) { instance_double(Process::Status, success?: false, exitstatus: 1) }

  it "exposes a schema with no required parameters" do
    schema = described_class.to_ollama_schema
    expect(schema.dig(:function, :name)).to eq("format_code")
    expect(schema.dig(:function, :parameters, :required)).to eq([])
  end

  describe "#call" do
    it "runs rubocop with auto-correct and reports success" do
      allow(Open3).to receive(:capture2e).with(env, *argv).and_return(["no offenses detected", status_success])
      expect(described_class.new.call).to eq("Format complete.\n\nno offenses detected")
    end

    it "reports a non-zero exit with the captured output" do
      allow(Open3).to receive(:capture2e).with(env, *argv).and_return(["3 offenses still present", status_failure])
      expect(described_class.new.call).to eq("Format had issues (exit 1).\n\n3 offenses still present")
    end
  end
end
