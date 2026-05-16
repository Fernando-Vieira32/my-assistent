require_relative "../../tools/current_time"

RSpec.describe CurrentTime do
  describe ".to_ollama_schema" do
    subject(:schema) { described_class.to_ollama_schema }

    it { expect(schema.dig(:function, :name)).to eq("current_time") }
    it { expect(schema.dig(:function, :parameters, :required)).to eq([]) }
  end

  describe "#call" do
    subject(:result) { described_class.new.call }

    context "when Time.now is 14:32:07" do
      before { allow(Time).to receive(:now).and_return(Time.new(2026, 5, 11, 14, 32, 7)) }

      it { expect(result).to eq("São 14 horas, 32 minutos e 7 segundos.") }
    end

    context "when hour, minute, second are single-digit" do
      before { allow(Time).to receive(:now).and_return(Time.new(2026, 5, 11, 3, 5, 9)) }

      it { expect(result).to eq("São 3 horas, 5 minutos e 9 segundos.") }
    end
  end
end
