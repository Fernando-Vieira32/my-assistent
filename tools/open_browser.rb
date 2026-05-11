# Tool: opens the user's default browser with no URL (about:blank).
# Single responsibility: spawn `xdg-open about:blank` and report the outcome
# as a plain String the model can read. Takes no arguments; never interpolates
# model-supplied text into the command.
class OpenBrowser < Tool
  tool_name "open_browser"
  tool_description "Opens the user's default web browser without any specific URL."

  def call(**)
    pid = Process.spawn("xdg-open", "about:blank", out: "/dev/null", err: "/dev/null")
    Process.detach(pid)
    "Browser opened successfully."
  rescue StandardError => e
    "Failed to open browser: #{e.message}"
  end
end
