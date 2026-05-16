require "json"
require "open3"

# Lifecycle and NDJSON IPC for the Python audio worker subprocess.
# Single responsibility: spawn the worker in its own process group,
# read events from its merged stdout/stderr stream (dropping `# `
# log lines), and forward JSON commands to its stdin. Mirrors the
# streaming shape of OllamaClient#stream_request — the caller iterates
# events via `#each_event do |evt| ... end`.
class VoiceWorker
  COMMENT_PREFIX = "# ".freeze
  SHUTDOWN_GRACE_S = 2.0

  def initialize(python_bin:, worker_script:, spawner: Open3, env: ENV.to_h)
    @python_bin = python_bin
    @worker_script = worker_script
    @spawner = spawner
    @env = env
    @stdin = nil
    @stdout = nil
    @wait_thr = nil
  end

  def start
    validate_paths!
    @stdin, @stdout, @wait_thr = @spawner.popen2e(
      @env.merge("PYTHONUNBUFFERED" => "1"),
      @python_bin, "-u", @worker_script,
      pgroup: true
    )
    @stdin.sync = true
  end

  def each_event
    while (line = @stdout.gets)
      stripped = line.chomp
      next if stripped.empty? || stripped.start_with?(COMMENT_PREFIX)

      begin
        yield JSON.parse(stripped)
      rescue JSON::ParserError
        next
      end
    end
  end

  def speak(text)
    send_command("action" => "speak", "text" => text)
  end

  def interrupt
    send_command("action" => "interrupt")
  end

  def shutdown
    send_command("action" => "shutdown")
    @stdin&.close
    wait_for_exit
    kill_process_group unless exited?
  end

  def alive?
    !!@wait_thr&.alive?
  end

  private

  def validate_paths!
    raise "Python binary not found at #{@python_bin}" unless File.executable?(@python_bin)
    raise "Worker script not found at #{@worker_script}" unless File.exist?(@worker_script)
  end

  def send_command(payload)
    return if @stdin.nil? || @stdin.closed?

    @stdin.puts(JSON.generate(payload))
  rescue IOError, Errno::EPIPE
    nil
  end

  def wait_for_exit
    return if @wait_thr.nil?

    deadline = Time.now + SHUTDOWN_GRACE_S
    sleep(0.05) until exited? || Time.now > deadline
  end

  def exited?
    @wait_thr&.value&.exited?
  rescue StandardError
    true
  end

  def kill_process_group
    return if @wait_thr.nil?

    Process.kill("-TERM", @wait_thr.pid)
  rescue Errno::ESRCH, Errno::EPERM
    nil
  end
end
