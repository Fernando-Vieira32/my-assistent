require_relative "../../tools/current_time"

RSpec.describe CurrentTime do
  it "exposes a schema with no required parameters" do
    schema = described_class.to_ollama_schema
    expect(schema.dig(:function, :name)).to eq("current_time")
    expect(schema.dig(:function, :parameters, :required)).to eq([])
  end

  describe "#call" do
    it "returns a pt-BR phrase with hour, minute, and second from Time.now" do
      allow(Time).to receive(:now).and_return(Time.new(2026, 5, 11, 14, 32, 7))
      expect(described_class.new.call).to eq("São 14 horas, 32 minutos e 7 segundos.")
    end

    it "does not zero-pad single-digit values (so TTS reads them naturally)" do
      allow(Time).to receive(:now).and_return(Time.new(2026, 5, 11, 3, 5, 9))
      expect(described_class.new.call).to eq("São 3 horas, 5 minutos e 9 segundos.")
    end
  end
end
