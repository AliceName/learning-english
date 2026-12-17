"""Repackage public safetensors by copying raw tensor bytes without loading torch."""
import hashlib
import json
import shutil
import struct
from pathlib import Path

ROOT=Path(__file__).resolve().parent
SOURCE=ROOT/'.cache/huggingface/hub/models--Qwen--Qwen2.5-1.5B-Instruct/snapshots/989aa7980e4cf806f80c7fef2b1adb7bc71aa306'
DEST=ROOT/'.cache/qwen-1p5b-sharded-989aa798-v1'

def main():
    source=SOURCE/'model.safetensors'
    with source.open('rb') as f:
        digest=hashlib.file_digest(f,'sha256').hexdigest()
    assert digest=='dd924a11b4c220f385b51ffa522daea7c9f3d850e31b162bb5661df483c6d3ee'
    DEST.mkdir(exist_ok=False)
    for name in ('config.json','generation_config.json'):
        shutil.copyfile(SOURCE/name,DEST/name)
    with source.open('rb') as f:
        n=struct.unpack('<Q',f.read(8))[0];header=json.loads(f.read(n));start=8+n
        tensors=sorted([(k,v) for k,v in header.items() if k!='__metadata__'],key=lambda kv:kv[1]['data_offsets'][0])
        groups=[];group=[];size=0
        for k,v in tensors:
            length=v['data_offsets'][1]-v['data_offsets'][0]
            if group and size+length>128*1024**2:groups.append(group);group=[];size=0
            group.append((k,v));size+=length
        if group:groups.append(group)
        mapping={};checks={};total=0
        for i,group in enumerate(groups):
            name=f'model-{i+1:05d}-of-{len(groups):05d}.safetensors';out=DEST/name
            h={'__metadata__':header.get('__metadata__',{'format':'pt'})};offset=0
            for k,v in group:
                length=v['data_offsets'][1]-v['data_offsets'][0]
                h[k]=dict(v,data_offsets=[offset,offset+length]);offset+=length;mapping[k]=name
            b=json.dumps(h,separators=(',',':')).encode();b+=b' '*((-len(b))%8)
            payload=hashlib.sha256()
            with out.open('wb') as o:
                o.write(struct.pack('<Q',len(b)));o.write(b)
                for k,v in group:
                    a,z=v['data_offsets'];f.seek(start+a);remaining=z-a
                    while remaining:
                        block=f.read(min(8*1024**2,remaining));assert block
                        payload.update(block);o.write(block);remaining-=len(block)
            with out.open('rb') as verify:
                verify.seek(8+len(b));actual=hashlib.file_digest(verify,'sha256').hexdigest()
            assert actual==payload.hexdigest()
            checks[name]=actual;total+=offset
    (DEST/'model.safetensors.index.json').write_text(json.dumps({'metadata':{'total_size':total},'weight_map':mapping},indent=2),encoding='utf-8')
    (DEST/'equivalence.json').write_text(json.dumps({'source_sha256':digest,'tensor_count':len(mapping),'payload_hashes':checks,'method':'raw tensor bytes and dtype/shape copied exactly; no quantization or conversion'},indent=2),encoding='utf-8')
    print(json.dumps({'shards':len(groups),'tensors':len(mapping),'bytes':total,'destination':str(DEST)}))

if __name__=='__main__':main()
