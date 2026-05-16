RSpec.describe VoiceTextNormalizer do
  subject(:normalizer) { described_class.new }

  describe "#normalize" do
    context "with nil input" do
      it { expect(normalizer.normalize(nil)).to eq("") }
    end

    context "with plain prose" do
      it { expect(normalizer.normalize("São 14h 30.")).to eq("São 14h 30.") }
    end

    context "with bold markers" do
      it { expect(normalizer.normalize("Chave **GPG ausente**.")).to eq("Chave GPG ausente.") }
    end

    context "with an orphan opening bold marker" do
      it { expect(normalizer.normalize("Importante **sem fechamento")).to eq("Importante sem fechamento") }
    end

    context "with an orphan closing bold marker" do
      it { expect(normalizer.normalize("sem abertura** olá")).to eq("sem abertura olá") }
    end

    context "with a trailing bare asterisk pair" do
      it { expect(normalizer.normalize("Algumas dicas: **")).to eq("Algumas dicas:") }
    end

    context "with triple asterisks (bold + italic)" do
      it { expect(normalizer.normalize("***muito importante***")).to eq("muito importante") }
    end

    context "with strikethrough markers" do
      it { expect(normalizer.normalize("Status: ~~ok~~ falhou.")).to eq("Status: ok falhou.") }
    end

    context "with orphan strikethrough markers" do
      it { expect(normalizer.normalize("texto solto ~~ aqui")).to eq("texto solto aqui") }
    end

    context "with blockquote line markers" do
      it { expect(normalizer.normalize("> citação\n> segunda")).to eq("citação\nsegunda") }
    end

    context "with inline code backticks" do
      it { expect(normalizer.normalize("recv-keys `ABC123`")).to eq("recv-keys ABC123") }
    end

    context "with fenced code blocks" do
      subject(:result) { normalizer.normalize("Rode o seguinte:\n```bash\nsudo apt-key adv\n```\nDepois reinicie.") }

      it { expect(result).to eq("Rode o seguinte: Depois reinicie.") }
    end

    context "with markdown links" do
      it { expect(normalizer.normalize("Veja [docs](http://x).")).to eq("Veja docs.") }
    end

    context "with bullet and numbered list markers" do
      subject(:result) { normalizer.normalize("Itens:\n- primeiro\n- segundo\n1. terceiro\n2. quarto") }

      it { expect(result).to include("primeiro") }
      it { expect(result).not_to include("-") }
      it { expect(result).not_to include("1.") }
    end

    context "with heading hash markers" do
      it { expect(normalizer.normalize("# Título\nTexto")).not_to include("#") }
    end

    context "with emoji characters" do
      subject(:result) { normalizer.normalize("Concluiu! 🎉 Deseja mais alguma coisa? 😊") }

      it { expect(result).not_to include("🎉") }
      it { expect(result).not_to include("😊") }
      it { expect(result).to include("Concluiu!") }
      it { expect(result).to include("Deseja mais alguma coisa?") }
    end

    context "with dingbat / misc-symbol emojis" do
      subject(:result) { normalizer.normalize("Status: ✅ pronto, com ⚠ avisos.") }

      it { expect(result).not_to include("✅") }
      it { expect(result).not_to include("⚠") }
      it { expect(result).to include("Status:") }
    end

    context "when text exceeds the character cap" do
      subject(:result) { described_class.new(max_chars: 30).normalize(input) }

      let(:input) { "Primeira parte curta.\n\nSegunda parte que não cabe." }

      it { expect(result).to start_with("Primeira parte curta.") }
      it { expect(result).to end_with("Resposta completa no terminal.") }
      it { expect(result).not_to include("Segunda parte") }
    end
  end
end
