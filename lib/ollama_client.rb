require "json"
require "net/http"
require "uri"

# HTTP client for the Ollama `/api/chat` endpoint.
# Single responsibility: speak HTTP to Ollama. No history, no business logic,
# no knowledge of tools beyond passing the `tools:` array straight through.
# In streaming mode it parses NDJSON and yields each decoded chunk to the
# caller; in non-stream mode it returns the full parsed JSON response.
class OllamaClient
  DEFAULT_URL   = "http://localhost:11434".freeze
  DEFAULT_MODEL = "assistant-local".freeze
  DEFAULT_READ_TIMEOUT = 600

  def initialize(base_url: ENV.fetch("OLLAMA_URL", DEFAULT_URL),
                 model: ENV.fetch("OLLAMA_MODEL", DEFAULT_MODEL),
                 read_timeout: DEFAULT_READ_TIMEOUT)
    @base_url = base_url
    @model = model
    @read_timeout = read_timeout
  end

  attr_reader :model

  def chat(messages:, tools: [], model: nil, stream: true, &on_chunk)
    payload = build_payload(messages: messages, tools: tools, model: model, stream: stream)
    uri = URI.join("#{@base_url}/", "api/chat")

    if stream
      stream_request(uri, payload, &on_chunk)
    else
      simple_request(uri, payload)
    end
  end

  private

  def build_payload(messages:, tools:, model:, stream:)
    payload = {
      model: model || @model,
      messages: messages,
      stream: stream
    }
    payload[:tools] = tools if tools && !tools.empty?
    payload
  end

  def stream_request(uri, payload)
    Net::HTTP.start(uri.host, uri.port, use_ssl: uri.scheme == "https") do |http|
      http.read_timeout = @read_timeout
      http.request(post_request(uri, payload)) do |response|
        ensure_success!(response)
        buffer = +""
        response.read_body do |body_chunk|
          buffer << body_chunk
          while (idx = buffer.index("\n"))
            line = buffer.slice!(0..idx).strip
            next if line.empty?

            yield JSON.parse(line) if block_given?
          end
        end
      end
    end
  end

  def simple_request(uri, payload)
    Net::HTTP.start(uri.host, uri.port, use_ssl: uri.scheme == "https") do |http|
      http.read_timeout = @read_timeout
      response = http.request(post_request(uri, payload))
      ensure_success!(response)
      JSON.parse(response.body)
    end
  end

  def post_request(uri, payload)
    request = Net::HTTP::Post.new(uri)
    request["Content-Type"] = "application/json"
    request["Accept"] = "application/x-ndjson"
    request.body = JSON.generate(payload)
    request
  end

  def ensure_success!(response)
    return if response.code.to_i.between?(200, 299)

    raise "Ollama HTTP #{response.code}: #{response.message}"
  end
end
