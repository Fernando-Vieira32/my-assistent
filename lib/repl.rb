# Read-Eval-Print loop on the terminal.
# Single responsibility: user-facing I/O. Reads lines from stdin, dispatches
# slash commands, prints streamed model output token-by-token, and surfaces
# transport errors as friendly messages. Knows nothing about HTTP, tools, or
# message shapes — it talks only to an `Assistant`.
class REPL
  PROMPT = "> ".freeze
  BANNER = "Assistente local pronto. Comandos: /reset  /exit".freeze

  def initialize(assistant, input: $stdin, output: $stdout)
    @assistant = assistant
    @input = input
    @output = output
  end

  def run
    @output.puts(BANNER)
    loop do
      @output.print(PROMPT)
      @output.flush
      line = @input.gets
      break if line.nil?

      input = line.strip
      next if input.empty?

      case input
      when "/exit", "/quit"
        @output.puts("até logo!")
        break
      when "/reset"
        @assistant.reset
        @output.puts("histórico apagado.")
      else
        handle_chat(input)
      end
    end
  end

  private

  def handle_chat(input)
    @assistant.chat(input) do |delta|
      @output.print(delta)
      @output.flush
    end
    @output.puts
  rescue StandardError => e
    @output.puts("[erro] #{e.class}: #{e.message}")
  end
end
