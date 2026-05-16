require_relative "../../tools/current_date"

RSpec.describe CurrentDate do
  describe ".to_ollama_schema" do
    subject(:schema) { described_class.to_ollama_schema }

    it { expect(schema.dig(:function, :name)).to eq("current_date") }
    it { expect(schema.dig(:function, :parameters, :required)).to eq([]) }
  end

  describe "#call" do
    subject(:result) { described_class.new.call }

    context "when Date.today is 2026-05-11" do
      before { allow(Date).to receive(:today).and_return(Date.new(2026, 5, 11)) }

      it { expect(result).to eq("Hoje é 11 de maio de 2026.") }
    end

    context "when Date.today is 2026-12-25" do
      before { allow(Date).to receive(:today).and_return(Date.new(2026, 12, 25)) }

      it { expect(result).to eq("Hoje é 25 de dezembro de 2026.") }
    end
  end
end
