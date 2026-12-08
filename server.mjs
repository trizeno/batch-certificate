export function handle() {
  return {status: 404, headers: {'content-type': 'text/plain; charset=utf-8'}, body: 'Not found'};
}
