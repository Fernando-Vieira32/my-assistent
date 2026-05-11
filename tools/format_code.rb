require "open3"

# Tool: runs RuboCop in auto-correct mode (-A) on the whole project.
# Single responsibility: invoke `bundle exec rubocop -A` and return the
# combined stdout/stderr as a plain String the model can read. Takes no
# arguments; never interpolates model-supplied text into the command.
# Intended as a building block for assistants that fix their own code:
# the model can call this after editing Ruby files to clean up style.
class FormatCode < Tool
  tool_name "format_code"
  tool_description "Runs RuboCop with auto-correct (-A) on the whole Ruby project to fix style and lint issues. " \
                   "Use when the user asks to format, lint, autofix, or clean up Ruby code style."

  def call(**)
    output, status = Open3.capture2e(
      { "LC_ALL" => "C" },
      "bundle", "exec", "rubocop", "-A"
    )
    prefix = status.success? ? "Format complete." : "Format had issues (exit #{status.exitstatus})."
    "#{prefix}\n\n#{output.strip}"
  end
end
