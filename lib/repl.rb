require "turn_lock"

# Read-Eval-Print loop on the terminal.
# Single responsibility: user-facing I/O. Reads lines from stdin, dispatches
# slash commands, prints streamed model output token-by-token, and surfaces
# transport errors as friendly messages. Knows nothing about HTTP, tools, or
# message shapes — it talks only to an `Assistant`. The TurnLock kwarg
# serializes turns against the voice channel: while a voice turn is mid-
# `Assistant#chat`, the REPL waits on Enter; while the user is typing,
# voice events still arrive but only one turn at a time touches the model.
class REPL
  PROMPT = "> ".freeze
  BANNER = "Assistente local pronto. Comandos: /reset  /exit".freeze

  def initialize(assistant, lock: TurnLock.new, input: $stdin, output: $stdout)
    @assistant = assistant
    @lock = lock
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
        @lock.synchronize { @assistant.reset }
        @output.puts("histórico apagado.")
      else
        handle_chat(input)
      end
    end
  end

  private

  def handle_chat(input)
    @lock.synchronize do
      @assistant.chat(input) do |delta|
        @output.print(delta)
        @output.flush
      end
    end
    @output.puts
  rescue StandardError => e
    @output.puts("[erro] #{e.class}: #{e.message}")
  end
end
