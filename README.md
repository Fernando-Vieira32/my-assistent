# my-assitent

A local conversational assistant for Ubuntu. Talks to a local
[Ollama](https://ollama.com) model (`qwen3:14b` by default) and uses native
tool calling to run a controlled set of system actions: open the default
browser, run `sudo apt update`. The chat always replies in Brazilian
Portuguese; everything else (code, schemas, system prompt, tool names) is
in English.

## Requirements

- Ruby 3.3.4
- Bundler 2.7+
- Ollama 0.20+ running locally on `http://localhost:11434`
- A pulled base model (default: `qwen3:14b`)

## Setup

```bash
cd /path/to/my-assitent
bundle install
```

Create the local environment file from the template and fill in your sudo
password (needed only by the `update_ubuntu` tool):

```bash
cp .env.example .env
chmod 600 .env
$EDITOR .env   # set SUDO_PASSWORD=...
```

Build the custom Ollama model that ships the assistant's system prompt:

```bash
ollama create assistant-local -f Modelfile
ollama run assistant-local "responda apenas 'pronto'"   # smoke test
```

## Run

```bash
./bin/assistant
```

REPL commands:

| Command  | Effect                          |
|----------|---------------------------------|
| `/reset` | Clear the conversation history. |
| `/exit`  | Quit the REPL.                  |

Example session:

```text
> olá, tudo bem?
Estou aqui, pronto para ajudar.
> abra o navegador
O navegador foi aberto com sucesso.
> atualize o ubuntu
A atualização foi concluída. ...
> /reset
histórico apagado.
> /exit
até logo!
```

## Available tools

| Tool name       | Arguments | What it does                          |
|-----------------|-----------|---------------------------------------|
| `open_browser`  | —         | Runs `xdg-open about:blank`.          |
| `update_ubuntu` | —         | Runs `sudo apt update` non-interactively, using the `SUDO_PASSWORD` env var. The password is fed via stdin and never reaches the model. |

## Adding a new tool

Tools are auto-loaded from `tools/*.rb`. To add one, drop a new file in
that directory and restart the REPL.

```ruby
# tools/show_uptime.rb
class ShowUptime < Tool
  tool_name "show_uptime"
  tool_description "Returns the system uptime."

  def call(**)
    `uptime`.strip
  end
end
```

The class must subclass `Tool`, declare `tool_name` and `tool_description`,
and implement `#call(**args)` returning a `String`. To take arguments,
declare a JSON Schema via `tool_parameters`:

```ruby
tool_parameters(
  type: "object",
  properties: { name: { type: "string" } },
  required: ["name"]
)

def call(name:)
  "hello, #{name}"
end
```

No registry edits or boot-code changes are needed — `ToolLoader` discovers
the file, `ToolRegistry` exposes the schema to the model, and the
`Assistant` orchestrates the tool-calling loop.

## Configuration

| Variable        | Default                    | Purpose                              |
|-----------------|----------------------------|--------------------------------------|
| `SUDO_PASSWORD` | _(required by `update_ubuntu`)_ | Fed via stdin to `sudo -S`.     |
| `OLLAMA_URL`    | `http://localhost:11434`   | Base URL of the Ollama daemon.       |
| `OLLAMA_MODEL`  | `assistant-local`          | Model name used for chat completions.|

## Development

```bash
bundle exec rake          # rubocop + rspec
bundle exec rspec         # tests only
bundle exec rubocop       # lint only
```

The source layout follows strict Single Responsibility:

| File                            | Owns                                          |
|---------------------------------|-----------------------------------------------|
| `lib/tool.rb`                   | Base class + DSL for tools.                   |
| `lib/tool_loader.rb`            | File discovery in `tools/`.                   |
| `lib/tool_registry.rb`          | Name → class map, schemas, invocation.        |
| `lib/conversation_history.rb`   | In-memory message store.                      |
| `lib/ollama_client.rb`          | HTTP communication with the Ollama API.       |
| `lib/assistant.rb`              | Chat-turn orchestration (tool-calling loop).  |
| `lib/repl.rb`                   | Terminal I/O loop + slash commands.           |

## Security notes

- The model can only invoke the tools registered in `tools/*.rb`. There is
  no arbitrary shell execution path.
- `SUDO_PASSWORD` is read inside `update_ubuntu` and fed via stdin to
  `sudo -S`. It is never placed in `argv` (where it would be visible to
  `ps`) and never enters the message stream sent to the model.
- `.env` is listed in `.gitignore` and documented as `chmod 600`.
- `open_browser` never interpolates model-supplied text into the command
  line; it always opens `about:blank`.
