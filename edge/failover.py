"""B-06a: talk to a blockchain with several nodes. When the node in use stops answering, move on to the next one.

Used only when RPC_FALLBACKS (a comma-separated list of extra node addresses) is set."""
import requests
from web3 import Web3
from web3.providers.rpc import HTTPProvider

DOWN = (requests.exceptions.ConnectionError, requests.exceptions.Timeout)


class FailoverProvider(HTTPProvider):
    def __init__(self, urls, **kw):
        super().__init__(urls[0], exception_retry_configuration=None, **kw)     # no retries here: the next node is the retry
        self.nodes = [self] + [HTTPProvider(u, exception_retry_configuration=None, **kw) for u in urls[1:]]
        self.current = 0

    def _ask(self, i, method, params):
        node = self.nodes[i]
        return HTTPProvider.make_request(node, method, params)

    def make_request(self, method, params):
        start, error = self.current, None
        for step in range(len(self.nodes)):
            i = (start + step) % len(self.nodes)
            try:
                reply = self._ask(i, method, params)
            except DOWN as e:
                error = e
                continue
            if i != start:
                self.current = i
                print(f"[chain] node {self.nodes[start].endpoint_uri} is not answering; using {self.nodes[i].endpoint_uri}", flush=True)
            # A transaction sent just before a node stopped may already be in the network: sending it again is then
            # refused. It is not lost, so answer with its hash and let the caller wait for the receipt.
            if error and method == "eth_sendRawTransaction" and reply.get("error"):
                raw = params[0]
                tx_hash = Web3.to_hex(Web3.keccak(hexstr=raw if isinstance(raw, str) else Web3.to_hex(raw)))
                if self._ask(i, "eth_getTransactionByHash", [tx_hash]).get("result"):
                    return {"jsonrpc": "2.0", "id": reply.get("id"), "result": tx_hash}
            return reply
        raise error
