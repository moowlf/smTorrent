import time
import logging
import threading
from urllib.parse import urlencode
from urllib.request import urlopen

from torrent import connection
from bencode import bencode


class PeerManager:

    def __init__(self, infodata) -> None:
        
        # Suppose to stop when variable is set to True
        self._should_end = False

        # Get the trackers from the torrent file
        self._trackers = infodata.announce_urls()
        logging.log(logging.INFO, f"Trackers: {self._trackers}")

        # Save the info hash and total length
        self._info_hash = infodata.info_hash()
        self._total_length = infodata.total_length()

        # Prepare the threads
        self._threads = []

        # Thread Lock
        self._lock = threading.Lock()

        # Peer Data Structure
        self._peers = {}
        self._peers_array = []
    
    def start(self, own_peer_id):
        
        for id, tracker in enumerate(self._trackers):
            if not tracker.startswith(("http://", "https://")):
                logging.log(logging.INFO, f"Skipping unsupported tracker scheme: {tracker}")
                continue
            self._threads.append(threading.Thread(target=self._connect, args=(tracker, own_peer_id), name=f"Tracker-{id}"))
            self._threads[-1].start()

    def _connect(self, tracker_url, own_peer_id):

        last_time = 0.0
        sleep_interval = 0
        first_announce = True

        while not self._should_end:

            # Wait for the next call
            if time.time() - last_time < sleep_interval:
                time.sleep(1)
                continue
            
            last_time = time.time()

            # Query the tracker
            params = connection.build_peer_request(
                self._info_hash,
                own_peer_id,
                left=self._total_length,
                event="started" if first_announce else None,
            )
            first_announce = False

            try:
                separator = "&" if "?" in tracker_url else "?"
                url = f"{tracker_url}{separator}{urlencode(params)}"
                with urlopen(url, timeout=10) as response:
                    content = response.read()

                # Decode the answer and wait for next call
                answer = bencode.decode_dictionary(content)[0]
                if "failure reason" in answer:
                    logging.log(logging.ERROR, f"Tracker {tracker_url} error: {answer['failure reason']}")
                    break

                sleep_interval = answer.get("interval", 60)
                
                # Add peers to the set (supports both compact bytes and dict list)
                raw_peers = answer.get("peers")
                parsed_peers = []
                if isinstance(raw_peers, bytes):
                    parsed_peers = connection.parse_compact_peers(raw_peers)
                elif isinstance(raw_peers, list):
                    for peer in raw_peers:
                        parsed_peers.append(f"{peer['ip'].decode()}:{peer['port']}")

                with self._lock:
                    for peer_addr in parsed_peers:
                        if peer_addr in self._peers:
                            continue
                        self._peers[peer_addr] = len(self._peers_array)
                        self._peers_array.append(peer_addr)
            
            except Exception as e:
                logging.log(logging.ERROR, f"Tracker {tracker_url} request failed: {e}")
                break
    

    def get_peer(self):

        with self._lock:
            if len(self._peers_array) == 0:
                return None

            peer = self._peers_array.pop()
            self._peers.pop(peer)
            return peer



    def wait_to_close(self):
        for thread in self._threads:
            thread.join()

    def terminate(self):
        self._should_end = True