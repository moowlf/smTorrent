import unittest
import bencode


class BencodeTest(unittest.TestCase):

    def test_encode_integer(self):
        encoded_data = bencode.encode_integer(42)
        self.assertEqual(encoded_data, b"i42e")

    def test_decode_integer(self):
        decoded_data, sz = bencode.decode_integer(b"i42e")
        self.assertEqual(decoded_data, 42)
        self.assertEqual(sz, 4)

    def test_encode_string(self):
        encoded_data = bencode.encode_string("spam")
        self.assertEqual(encoded_data, b"4:spam")

    def test_decode_string(self):
        decoded_data, sz = bencode.decode_string(b"4:spam")
        self.assertEqual(decoded_data, b"spam")
        self.assertEqual(sz, 6)

    def test_decode_list(self):
        decoded_data, sz = bencode.decode_list(b"l4:spami42ee")
        self.assertEqual(decoded_data, [b"spam", 42])
        self.assertEqual(sz, 12)

    def test_encode_list(self):
        encoded = bencode.encode_list([42, "spam", ["moowlf"]])
        self.assertEqual(encoded, b"li42e4:spaml6:moowlfee")

    def test_empty_dictionary(self):
        with self.assertRaises(bencode.BencodeException) as cm:
            bencode.decode_dictionary(b"")
        self.assertEqual(str(cm.exception), "Decoding empty dictionary is undefined behaviour")

    def test_simple_dictionary(self):
        decoded_dict, _ = bencode.decode_dictionary(b"d4:name5:Alice3:agei42ee")
        self.assertEqual(decoded_dict, {"name": b"Alice", "age": 42})

    def test_nested_dictionary(self):
        decoded_dict, _ = bencode.decode_dictionary(b"d4:infod4:name10:MyFile.txt6:lengthi1000ee4:useri10ee")
        self.assertEqual(decoded_dict, {
            "info": {
                "name": b"MyFile.txt",
                "length": 1000
            },
            "user": 10
        })

    def test_invalid_key(self):
        with self.assertRaises(bencode.BencodeException) as cm:
            bencode.decode_dictionary(b"d1:keyi10e")  # Key must be a string

    def test_encode_decode_roundtrip(self):
        data = {"name": b"Bob", "age": 30, "info": {"files": [b"file1.txt", b"file2.jpg"]}}
        encoded_data = bencode.encode_dictionary(data)
        self.assertIsInstance(encoded_data, bytes)
        decoded_dict, _ = bencode.decode_dictionary(encoded_data)
        self.assertEqual(data, decoded_dict)

    def test_encode_dictionary_sorts_keys(self):
        data = {"z": 1, "a": 2, "m": 3}
        self.assertEqual(bencode.encode_dictionary(data), b"d1:ai2e1:mi3e1:zi1ee")

    def test_encode_utf8_string(self):
        encoded = bencode.encode_string("café")
        self.assertEqual(encoded, b"5:caf\xc3\xa9")
        decoded, sz = bencode.decode_string(encoded)
        self.assertEqual(decoded, "café".encode("utf-8"))
        self.assertEqual(sz, len(encoded))

    def test_encode_list_with_bytes(self):
        encoded = bencode.encode_list([b"dir", b"file.bin"])
        self.assertEqual(encoded, b"l3:dir8:file.bine")

    def test_decode_invalid_integers(self):
        for bad in (b"ie", b"i-e", b"i-0e", b"i01e", b"i-01e", b"i42"):
            with self.assertRaises(bencode.BencodeException):
                bencode.decode_integer(bad)

    def test_decode_truncated_string(self):
        with self.assertRaises(bencode.BencodeException):
            bencode.decode_string(b"10:short")

    def test_decode_list_invalid_element(self):
        with self.assertRaises(bencode.BencodeException):
            bencode.decode_list(b"lxe")

    def test_decode_dictionary_missing_value(self):
        with self.assertRaises(bencode.BencodeException):
            bencode.decode_dictionary(b"d3:key")

    def test_encode_empty_string(self):
        encoded_data = bencode.encode_string("")
        self.assertEqual(encoded_data, b"0:")

    def test_decode_empty_string(self):
        decoded_data, sz = bencode.decode_string(b"0:")
        self.assertEqual(decoded_data, b"")
        self.assertEqual(sz, 2)

    def test_decode_invalid_integer_format(self):
        with self.assertRaises(bencode.BencodeException):
            bencode.decode_integer(b"invalid")

    def test_decode_invalid_integer_value(self):
        with self.assertRaises(bencode.BencodeException):
            bencode.decode_integer(b"iabcde")

    def test_decode_string_missing_colon(self):
        with self.assertRaises(bencode.BencodeException):
            bencode.decode_string(b"invalid format")

    def test_decode_string_negative_size(self):
        with self.assertRaises(bencode.BencodeException):
            bencode.decode_string(b"-1:data")

    def test_decode_string_invalid_size(self):
        with self.assertRaises(bencode.BencodeException):
            bencode.decode_string(b"abc:data")

    def test_extract_raw_dict_value_preserves_original_bytes(self):
        # Raw dict intentionally has unsorted keys inside 'info' to verify exact byte slicing
        raw_info = b"d4:name4:test6:lengthi42ee"
        raw_torrent = b"d8:announce10:http://a/b4:info" + raw_info + b"e"
        self.assertEqual(bencode.extract_raw_dict_value(raw_torrent, b"info"), raw_info)

    def test_extract_raw_dict_value_missing_key(self):
        with self.assertRaises(bencode.BencodeException):
            bencode.extract_raw_dict_value(b"d3:foo3:bare", b"info")


if __name__ == "__main__":
    unittest.main()

