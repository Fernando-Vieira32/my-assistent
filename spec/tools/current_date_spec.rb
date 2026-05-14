require_relative "../../tools/current_date"

RSpec.describe CurrentDate do
  it "exposes a schema with no required parameters" do
    schema = described_class.to_ollama_schema
    expect(schema.dig(:function, :name)).to eq("current_date")
    expect(schema.dig(:function, :parameters, :required)).to eq([])
  end

  describe "#call" do
    it "returns a pt-BR phrase with day, month name, and year from Date.today" do
      allow(Date).to receive(:today).and_return(Date.new(2026, 5, 11))
      expect(described_class.new.call).to eq("Hoje é 11 de maio de 2026.")
    end

    it "uses the right month name for each month" do
      allow(Date).to receive(:today).and_return(Date.new(2026, 12, 25))
      expect(described_class.new.call).to eq("Hoje é 25 de dezembro de 2026.")
    end
  end
end
