require "open3"

# Tool: runs `sudo apt update` non-interactively.
# Single responsibility: execute the system command and return its combined
# stdout/stderr as a plain String. The sudo password is read from
# `ENV["SUDO_PASSWORD"]` and fed via stdin (never via argv, never in the
# message stream sent to the model).
class UpdateUbuntu < Tool
  tool_name "update_ubuntu"
  tool_description "Runs 'sudo apt update' and returns the command output."

  def call(**)
    password = ENV.fetch("SUDO_PASSWORD", nil)
    return "Error: SUDO_PASSWORD not configured in .env." if password.nil? || password.empty?

    output, status = Open3.capture2e(
      { "LC_ALL" => "C" },
      "sudo", "-S", "-p", "", "apt", "update",
      stdin_data: "#{password}\n"
    )
    prefix = status.success? ? "Update completed." : "Update failed (exit #{status.exitstatus})."
    "#{prefix}\n\n#{output.strip}"
  end
end
