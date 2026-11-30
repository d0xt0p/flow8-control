"""Core regression checks requiring only Python's standard library."""
import asyncio
import math
from pathlib import Path
import struct
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "flow8_control"))
from backend.protocol import *
from backend.model import State, validate
from backend.controller import Controller

def dump(values=None):
    data = bytearray(3068)
    data[:len(HEADER)] = HEADER
    data[-1] = 0xF7
    for key, (msb, positions, bits) in LEVEL_LAYOUT.items():
        for byte, pos, bit in zip(struct.pack("<f", (values or {}).get(key,-12.5)),positions,bits):
            data[pos]=byte&127
            data[msb]|=((byte>>7)&1)<<bit
    return bytes(data)

class CoreTests(unittest.TestCase):
    def test_all_decoders(self):
        for key in LEVEL_LAYOUT:
            for value in (-144,-70,-29.55,-11.76,-6.92,0,10):
                with self.subTest(key=key,value=value):
                    self.assertAlmostEqual(parse_dump(dump({key:value}))[key]['db'],value,places=2)

    def test_mon_independence(self):
        result=parse_dump(dump({'mon1':-6.92,'mon2':-11.76}))
        self.assertEqual(result['mon1']['db'],-6.92)
        self.assertEqual(result['mon2']['db'],-11.76)

    def test_fragmented_sysex(self):
        data=dump(); reader=SysExReader()
        self.assertEqual(reader.feed(b'\xb0\x07\x00'+data[:88]),[])
        self.assertEqual(reader.feed(b'\xf8\xfe'+data[88:]),[data])
        self.assertEqual(reader.feed(data+data),[data,data])

    def test_invalid_dump(self):
        for bad in (dump()[:-1], b'', dump({'main':math.nan}),dump()[:-1]+b'\x00'):
            with self.assertRaises(ValueError): parse_dump(bad)

    def test_reset_blocked(self):
        for slot in (0,16,True,-1,1.5):
            with self.assertRaises(ValueError): snapshot(slot)

    def test_invalid_commands(self):
        for command in ({'op':'reset'},{'op':'level','target':[],'value':1},
                        {'op':'level','target':'main','value':math.nan},
                        {'op':'phantom','target':'ch3','value':True},
                        {'op':'mute','target':'ch1','value':'false'}):
            with self.assertRaises(ValueError): validate(command)

    def test_scale(self):
        for value in range(128): self.assertEqual(db_to_cc(cc_to_db(value)),value)

    def test_midi_channels(self):
        self.assertEqual(cc(9,7,50),bytes.fromhex('b8 07 32'))
        self.assertEqual(cc(10,7,50),bytes.fromhex('b9 07 32'))

    def test_command_does_not_fake_state(self):
        state=State();state.update({'main':{'cc':99,'db':-7.78}})
        state.record({'op':'level','target':'main','value':110})
        self.assertEqual(state.levels['main']['cc'],99)
        state.sync_clock-=41;self.assertFalse(state.fresh)

class CommandTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        class Hardware:
            def __init__(self): self.messages=[]; self.refresh=asyncio.Event()
            async def send(self,data): self.messages.append(data)
        self.hardware=Hardware();self.state=State();self.state.update({})
        self.controller=Controller(self.state,self.hardware)

    async def test_phantom_order(self):
        original=self.hardware.send
        async def send(data):
            await original(data)
            async def feedback():
                await asyncio.sleep(.01)
                key='mute' if data[1]==5 else 'phantom'
                self.state.parameters['ch1'][key]={'value':bool(data[2]),'midi':bool(data[2])}
                self.state.update({})
            asyncio.create_task(feedback())
        self.hardware.send=send
        await self.controller.command({'op':'phantom','target':'ch1','value':True})
        self.assertEqual(self.hardware.messages,[bytes.fromhex('b0 05 7f'),bytes.fromhex('b0 0c 7f')])
        self.assertTrue(self.hardware.refresh.is_set())

    async def test_volume_refresh(self):
        await self.controller.command({'op':'level','target':'mon2','value':80})
        self.assertEqual(self.hardware.messages,[bytes.fromhex('b9 07 50')])
        self.assertTrue(self.hardware.refresh.is_set())
        self.assertIsNone(self.state.levels['mon2']['cc'])

    async def test_all_mute(self):
        await self.controller.command({'op':'all_mute'})
        data=self.hardware.messages[0]
        self.assertEqual(len(data),24)
        self.assertEqual(data[-3:],bytes.fromhex('bf 01 7f'))

if __name__ == '__main__': unittest.main(verbosity=2)
