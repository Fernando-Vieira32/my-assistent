---
date: 2026-05-11
topic: assistente-local-ollama
---

# Assistente Virtual Local com Ollama + Ruby

## O Que Estamos Construindo

Um assistente conversacional local em Ruby rodando em Ubuntu, conversando com o modelo `qwen3:14b` via API HTTP do Ollama (`http://localhost:11434`), com suporte a **tool calling** nativo. Interface inicial: CLI interativo (REPL). Duas tools iniciais: `abrir_navegador` (sem parâmetros, abre o navegador padrão) e `atualizar_ubuntu` (executa `sudo apt update` e devolve o output ao modelo).

A arquitetura separa **núcleo** (orquestrador + tools + loop de tool calling) da **camada de I/O** (CLI), preparando o terreno para futuras adições — voz, monitoramento, automações, memória persistente — sem reescrita.

## Por Que Esta Abordagem

- **CLI REPL primeiro** valida toda a lógica de orquestração e tool calling com o menor esforço; trocar `gets`/`puts` por captura de áudio + TTS é uma troca de I/O, não de núcleo.
- **Tools como classes Ruby auto-carregadas** atendem "modular e escalável" sem framework. Adicionar a 3ª tool = criar um arquivo em `tools/`.
- **Segredos via env** isola credenciais do modelo: a tool lê `ENV["SUDO_PASSWORD"]`, executa via `sudo -S`, e o modelo só recebe o stdout. Nunca vê a senha.

## Decisões-Chave

- **Interface**: CLI interativo (`bin/assistant`), loop `gets` → `chat()` → `puts`. **Por quê**: simples, mesmo núcleo serve voz/HTTP depois.
- **Memória**: multi-turn em memória RAM dentro da sessão (array `messages` enviado inteiro ao Ollama a cada turno). Reseta ao sair. Persistência fica para depois.
- **Tool calling**: nativo do Ollama (`tools:` no payload do `/api/chat`), conforme `docs.ollama.com/capabilities/tool-calling`. Sem parsing manual.
- **Auto-carregamento de tools**: `ToolRegistry` lê `tools/*.rb` no startup, cada tool se registra com seu schema JSON + bloco `call`.
- **Tool `abrir_navegador`**: sem parâmetros. Apenas dispara `xdg-open about:blank` (ou `x-www-browser`). Tools com URL específica = evolução futura.
- **Tool `atualizar_ubuntu`**: `echo "$SUDO_PASSWORD" | sudo -S apt update 2>&1`, captura saída combinada, retorna como string ao modelo. Senha vem de `.env` via `dotenv`.
- **Modelfile**: customiza system prompt para ensinar quando usar cada tool, formato de resposta, e "nunca inventar comandos". Compilado via `ollama create assistant-local -f Modelfile`.
- **Streaming**: ativado (`stream: true`) para resposta token-a-token no terminal. Boa UX, baixo custo.
- **Segurança**: `.env` em `.gitignore`, `chmod 600 .env`, zero `eval`/`system` com input do modelo. Tools são whitelist explícita.
- **Qualidade de código (RuboCop)**: linter ativo desde o início, com `.rubocop.yml` na raiz. Configuração padrão da comunidade Ruby + ajustes pontuais conforme necessário. Executável via `bundle exec rubocop`.
- **Testes (RSpec)**: cada tool e o orquestrador têm specs. Cliente Ollama é mockado (sem chamadas HTTP reais nos testes). Comandos de sistema (`xdg-open`, `apt update`) são stubados — testamos que a tool *chamaria* o comando certo, não a execução real. `bundle exec rspec` na raiz.

## Estrutura de Pastas (preview)

```
my-assitent/
├── Gemfile
├── Modelfile
├── Rakefile                   # tasks: rubocop, rspec, default
├── .env.example
├── .gitignore
├── .rubocop.yml
├── .rspec
├── bin/
│   └── assistant
├── lib/
│   ├── assistant.rb           # orquestrador (loop chat + tool calling)
│   ├── ollama_client.rb       # wrapper HTTP do Ollama
│   └── tool_registry.rb       # carrega e expõe tools/*.rb
├── tools/
│   ├── abrir_navegador.rb
│   └── atualizar_ubuntu.rb
└── spec/
    ├── spec_helper.rb
    ├── assistant_spec.rb
    ├── ollama_client_spec.rb
    ├── tool_registry_spec.rb
    └── tools/
        ├── abrir_navegador_spec.rb
        └── atualizar_ubuntu_spec.rb
```

## Perguntas em Aberto

- **Logging**: por enquanto `puts` no terminal; logger em arquivo quando o projeto crescer.
- **Roadmap futuro registrado** (não implementar agora): voz (whisper + piper), monitoramento de sistema, automações, memória persistente, análise inteligente.

## Próximos Passos

→ `/compound-engineering:workflows:plan` — transforma este brainstorm em plano de implementação detalhado (código completo do orquestrador, Modelfile, Gemfile, tools, instruções de execução).
→ Ou refinar mais alguma decisão acima antes de planejar.
