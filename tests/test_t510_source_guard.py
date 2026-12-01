"""Independent integer and primitive truth-table checks for mapped source gates."""
import unittest
import json
from pathlib import Path
import tempfile
from scripts.t510_source_guard_check import vectors,LIMIT,RATE
from scripts.t510_source_prewarm_netlist_check import evaluate
from scripts.t510_source_phase_netlist_check import check

class SourceGuardTests(unittest.TestCase):
    def test_reference_includes_limits_signed_overflow_and_zero(self):
        cases={(d,r):bad for d,r,bad in vectors()}
        for pair,want in [((0,0),0),((LIMIT,0),0),((-LIMIT,0),0),((LIMIT,1),1),
                          ((-LIMIT,-1),1),((LIMIT,-1),0),((-LIMIT,1),0),((0,RATE+1),1),
                          ((-(1<<63),-(1<<63)),1),(((1<<63)-1,(1<<63)-1),1)]:
            self.assertEqual(cases[pair],want)

    def constant(self,cells,name,value):
        cells[name]={'name':name,'ref':'FDRE','sequential':1,'init':"1'b"+str(value),'inputs':{}}
        return name+'/Q'

    def test_mapped_carry_matches_integer_addition_including_ripple(self):
        for width in (4,8):
            mask=(1<<width)-1
            for a,b,ci in ((0,0,0),(mask,1,0),(mask,0,1),(mask,mask,1),(5,7,1),(mask//2,1,0)):
                cells={};inputs={'CI':self.constant(cells,'ci',ci),'CI_TOP':'','CYINIT':''}
                for bit in range(width):
                    x=self.constant(cells,f'a{bit}',(a>>bit)&1);y=self.constant(cells,f'b{bit}',(b>>bit)&1)
                    cells[f'xor{bit}']={'ref':'LUT2','sequential':0,'init':"4'h6",'inputs':{'I0':x,'I1':y}}
                    inputs[f'DI[{bit}]']=x;inputs[f'S[{bit}]']=f'xor{bit}/O'
                cells['carry']={'ref':f'CARRY{width}','sequential':0,'init':'','carry_type':'SINGLE_CY8','inputs':inputs}
                actual=sum(evaluate(cells,f'carry/O[{bit}]',1024)<<bit for bit in range(width))
                self.assertEqual(actual,(a+b+ci)&mask)
                self.assertEqual(evaluate(cells,f'carry/CO[{width-1}]',1024),(a+b+ci)>>width)

    def test_mapped_dual_output_lut_uses_correct_init_slice(self):
        init=sum((n.bit_count()%2)<<n for n in range(64))
        for value in range(64):
            cells={};inputs={f'I{k}':self.constant(cells,f'i{k}',(value>>k)&1) for k in range(6)}
            cells['lut']={'ref':'LUT6_2','sequential':0,'init':f"64'h{init:x}",'inputs':inputs}
            self.assertEqual(evaluate(cells,'lut/O6',4),value.bit_count()%2)
            self.assertEqual(evaluate(cells,'lut/O5',4),(value&31).bit_count()%2)

    def test_phase_gate_covers_negative_frequency_and_rejects_fourth_sample_flip(self):
        for corrupt in (False,True):
            with self.subTest(corrupt=corrupt), tempfile.TemporaryDirectory() as temporary:
                directory=Path(temporary)
                cells={}
                inputs={}
                for bit in range(2):
                    inputs['I'+str(bit)]=self.constant(cells,f'source/frequency_reg[{bit}]',0)
                    inputs['I'+str(bit+2)]=self.constant(cells,f'source/raw_counter_reg[{bit+2}]',0)
                targets={}
                for sample in range(4):
                    for bit in range(60,64):
                        init=0
                        for pattern in range(16):
                            frequency=pattern&3
                            raw=(pattern>>2)*4
                            multiplier=(1,-1,2,0)[frequency]
                            value=(((raw+sample)*multiplier<<60)%(1<<64)>>bit)&1
                            if corrupt and sample==3 and bit==63:
                                value^=1
                            init|=value<<pattern
                        name=f'sample{sample}-bit{bit}'
                        cells[name]={'ref':'LUT4','sequential':0,'init':f"16'h{init:x}",'inputs':inputs}
                        for channel in range(8):
                            targets[f'{channel}/{sample}/{bit}']=name+'/O'
                (directory/'cone.jsonl').write_text('\n'.join(json.dumps(dict(value,name=key)) for key,value in cells.items())+'\n')
                (directory/'target.json').write_text(json.dumps({'drivers':targets}))
                if corrupt:
                    with self.assertRaisesRegex(RuntimeError,'mapped source carrier phase'):
                        check(directory)
                    result=json.loads((directory/'result.json').read_text())
                    self.assertEqual(result['mismatches'],144)
                else:
                    self.assertEqual(check(directory)['checks'],2304)

if __name__=='__main__':unittest.main()
