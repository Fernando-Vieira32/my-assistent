RSpec.describe VoiceTextNormalizer do
  subject(:normalizer) { described_class.new }

  describe "#normalize" do
    it "returns an empty string for nil input" do
      expect(normalizer.normalize(nil)).to eq("")
    end

    it "passes through plain prose unchanged" do
      expect(normalizer.normalize("São 14h 30.")).to eq("São 14h 30.")
    end

    it "strips ** bold ** markers" do
      expect(normalizer.normalize("Chave **GPG ausente**.")).to eq("Chave GPG ausente.")
    end

    it "strips inline `code` backticks while keeping the content" do
      expect(normalizer.normalize("recv-keys `ABC123`")).to eq("recv-keys ABC123")
    end

    it "drops fenced code blocks entirely" do
      input = "Rode o seguinte:\n```bash\nsudo apt-key adv\n```\nDepois reinicie."
      expect(normalizer.normalize(input)).to eq("Rode o seguinte: Depois reinicie.")
    end

    it "strips markdown links to plain anchor text" do
      expect(normalizer.normalize("Veja [docs](http://x).")).to eq("Veja docs.")
    end

    it "removes bullet and numbered list markers" do
      input = "Itens:\n- primeiro\n- segundo\n1. terceiro\n2. quarto"
      expect(normalizer.normalize(input)).to include("primeiro")
      expect(normalizer.normalize(input)).not_to include("-")
      expect(normalizer.normalize(input)).not_to include("1.")
    end

    it "removes heading hash markers" do
      expect(normalizer.normalize("# Título\nTexto")).not_to include("#")
    end

    it "strips emojis so TTS does not vocalize 'party popper' / 'smiling face'" do
      input = "Concluiu! 🎉 Deseja mais alguma coisa? 😊"
      result = normalizer.normalize(input)
      expect(result).not_to include("🎉")
      expect(result).not_to include("😊")
      expect(result).to include("Concluiu!")
      expect(result).to include("Deseja mais alguma coisa?")
    end

    it "strips dingbat / misc-symbol emojis (✅ ⚠ etc.)" do
      input = "Status: ✅ pronto, com ⚠ avisos."
      result = normalizer.normalize(input)
      expect(result).not_to include("✅")
      expect(result).not_to include("⚠")
      expect(result).to include("Status:")
    end

    context "when text exceeds the character cap" do
      subject(:normalizer) { described_class.new(max_chars: 30) }

      it "truncates to the first paragraph and appends the trailer" do
        input = "Primeira parte curta.\n\nSegunda parte que não cabe."
        result = normalizer.normalize(input)
        expect(result).to start_with("Primeira parte curta.")
        expect(result).to end_with("Resposta completa no terminal.")
        expect(result).not_to include("Segunda parte")
      end
    end
  end
end
