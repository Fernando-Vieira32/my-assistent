# Discovers Tool implementations on disk.
# Single responsibility: scan `tools_dir` and `require` every `.rb` file,
# then return the list of concrete `Tool` subclasses found. Does not know
# about registries, schemas, or invocation.
class ToolLoader
  def initialize(tools_dir:)
    @tools_dir = tools_dir
  end

  def load
    pattern = File.join(File.expand_path(@tools_dir), "*.rb")
    Dir.glob(pattern).each { |file| require file }
    Tool.descendants
  end
end
