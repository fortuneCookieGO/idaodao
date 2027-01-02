from pathlib import Path
import struct,sys,unittest
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT));sys.path.insert(0,str(ROOT/'static/mall'))
from emulate_empty_actor import CPU,OUTPUT
import langwen_advanced_protocol as p


class OriginalAdvancedCodec(unittest.TestCase):
    ACTOR=281475032260659
    def request(self,mid,body):return struct.pack('>IIIIQI',28+len(body),mid,0,1,self.ACTOR,mid)+body
    def native(self,mid,body):
        c=CPU(struct.pack('>I',mid)+body)
        self.assertEqual(c.run(0x3cd62b0 if mid>=0x8000 else 0x3c1ea60),(0,4+len(body)))
        return c
    def test_smelt_swap_original_decoders(self):
        costs=struct.pack('>i',2)+struct.pack('>iiB',35,1,1)+struct.pack('>iiB',432110101,2,0)
        for mid,body in [(0x435a,costs),(0x435c,struct.pack('>iiiB',0,35,1,1)+costs)]:
            c=self.native(mid,body);command=p.decode_request(mid,self.request(mid,body),self.ACTOR)
            self.assertEqual(command['costs'],[dict(position=35,count=1,in_bag=1),dict(position=432110101,count=2,in_bag=0)])
            base=OUTPUT+4
            if mid==0x435c:
                self.assertEqual(command['target'],dict(position=35,count=1,in_bag=1))
                self.assertEqual([c.read(base+i,s)for i,s in ((0,4),(4,4),(8,4),(12,1))],[0,35,1,1])
            for end in range(len(body)):
                with self.assertRaises(ValueError):p.decode_request(mid,self.request(mid,body[:end]),self.ACTOR)
                self.assertNotEqual(CPU(struct.pack('>I',mid)+body[:end]).run(0x3c1ea60)[0],0)
        c=self.native(0x435d,p.swap_response(1,dict(position=35,count=1,in_bag=1),432110101,432110102)[12:])
        self.assertEqual([c.read(OUTPUT+4+i,s)for i,s in ((0,4),(4,4),(8,4),(12,4),(16,1),(17,4),(21,4))],[0,1,35,1,1,432110101,432110102])
        self.native(0x435b,p.smelt_response()[12:])
    def test_original_scheme_requests_and_replies(self):
        text='方案二'.encode()+b'\0';name=struct.pack('>I',len(text))+text
        samples=[(0x8ac3,struct.pack('>i',2),'langwen_scheme_switch'),(0x8ac7,struct.pack('>i',2),'langwen_scheme_delete'),
                 (0x8ac5,name+struct.pack('>i',-1),'langwen_scheme_create'),(0x8ac9,struct.pack('>i',2)+name,'langwen_scheme_rename')]
        for mid,body,action in samples:
            self.native(mid,body);command=p.decode_request(mid,self.request(mid,body),self.ACTOR)
            self.assertEqual(command['action'],action)
            reply=p.scheme_response(action,index=2,name='方案二');self.native(int.from_bytes(reply[4:8],'big'),reply[12:])
            for end in range(len(body)):
                with self.assertRaises(ValueError):p.decode_request(mid,self.request(mid,body[:end]),self.ACTOR)
                self.assertNotEqual(CPU(struct.pack('>I',mid)+body[:end]).run(0x3cd62b0)[0],0)
        with self.assertRaises(ValueError):p.scheme_response('langwen_scheme_create',name='字'*11)
    def test_reward_view_and_batch_decompose_codec(self):
        def parse(body):
            ret,=struct.unpack_from('>i',body);offset=4
            module_type,show_type,star,count=struct.unpack_from('>ihii',body,offset);offset+=14
            self.assertEqual((module_type,show_type,star),(0,0,0))
            entries=[]
            for _ in range(count):
                mr,rt=struct.unpack_from('>ii',body,offset)
                self.assertEqual(mr,0)
                if rt==2:
                    money_type,money_count,pad=struct.unpack_from('>iii',body,offset+8)
                    self.assertEqual(pad,0);entries.append(('money',money_type,money_count))
                else:
                    self.assertEqual(rt,1)
                    item_id,item_count,bind=struct.unpack_from('>iiB',body,offset+8)
                    self.assertEqual(body[offset+17:offset+20],b'\0'*3)
                    entries.append(('item',item_id,item_count,bind))
                offset+=20
            self.assertEqual(body[offset:],bytes(20));offset+=20
            self.assertEqual(offset,len(body))
            return ret,entries
        reply=p.smelt_response(entries=[dict(kind='money',money_type=1,count=5944000),dict(kind='money',money_type=19,count=864)])
        self.assertEqual(struct.unpack('>I',reply[:4])[0],len(reply));self.assertEqual(int.from_bytes(reply[4:8],'big'),0x435b)
        self.assertEqual(parse(reply[12:]),(0,[('money',1,5944000),('money',19,864)]))
        empty=p.smelt_response()
        self.assertEqual(empty[12:16],b'\0'*4);self.assertEqual(len(empty[12:]),38)
        failed=p.smelt_response(-120008);self.assertEqual(struct.unpack('>i',failed[12:16])[0],-120008);self.assertEqual(failed[16:],bytes(34))
        decomposed=p.batch_decompose_response(entries=[dict(kind='item',item_id=432340007,count=5,bind=1),dict(kind='money',money_type=1,count=50000)])
        self.assertEqual(int.from_bytes(decomposed[4:8],'big'),0x438d)
        self.assertEqual(parse(decomposed[12:]),(0,[('item',432340007,5,1),('money',1,50000)]))
        bad=p.batch_decompose_response(-120008);self.assertEqual(struct.unpack('>i',bad[12:16])[0],-120008);self.assertEqual(bad[16:],bytes(34))
        body=struct.pack('>i',2)+struct.pack('>iiBi',1,1,0,432130104)+struct.pack('>iiBi',10,2,1,432130101)
        command=p.decode_request(0x438c,self.request(0x438c,body),self.ACTOR)
        self.assertEqual(command,dict(action='langwen_batch_decompose',targets=[
            dict(position=1,count=1,in_bag=0,tid=432130104),dict(position=10,count=2,in_bag=1,tid=432130101)]))
        for invalid in (b'',struct.pack('>i',0),struct.pack('>i',p.MAX_BATCH_DECOMPOSE+1),
                        struct.pack('>i',1)+struct.pack('>iiBi',1,0,0,432130104),
                        struct.pack('>i',1)+struct.pack('>iiBi',1,1,2,432130104),
                        struct.pack('>i',1)+struct.pack('>iiBi',-1,1,0,432130104),
                        body+struct.pack('>iiBi',0,1,0,432130104),
                        body[:len(body)-1],
                        struct.pack('>i',2)+struct.pack('>iiBi',1,1,0,432130104)*2):
            with self.assertRaises(ValueError):p.decode_request(0x438c,self.request(0x438c,invalid),self.ACTOR)
        with self.assertRaises(ValueError):p.decode_request(0x438c,self.request(0x438c,body),self.ACTOR+1)

    def test_counts_ownership_and_tail(self):
        for mid,max_count,prefix in [(0x435a,32,b''),(0x435c,16,struct.pack('>iiiB',0,35,1,1))]:
            for count in(-1,max_count+1):
                with self.assertRaises(ValueError):p.decode_request(mid,self.request(mid,prefix+struct.pack('>i',count)),self.ACTOR)
        body=struct.pack('>i',1)
        with self.assertRaises(ValueError):p.decode_request(0x8ac3,self.request(0x8ac3,body),self.ACTOR+1)
        with self.assertRaises(ValueError):p.decode_request(0x8ac3,self.request(0x8ac3,body+b'\0'),self.ACTOR)

if __name__=='__main__':unittest.main()
