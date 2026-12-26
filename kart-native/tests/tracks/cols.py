"""Every column that ever differs: name, first tick, how many ticks, the values."""
import sys,array,struct,collections
sys.path.insert(0,__file__.rsplit('/',2)[0]+'/multi'); from compare import load,value,is_nan
d=sys.argv[1]; names=open(d+'/names.txt').read().split(); a,b=load(d+'/js.bin'),load(d+'/cpp.bin'); w=len(names); seen={}
for i,(x,y) in enumerate(zip(a,b)):
    if x!=y and not(is_nan(x) and is_nan(y)): seen.setdefault(names[i%w],[i//w,0,value(x),value(y)])[1]+=1
for n,v in sorted(seen.items(),key=lambda e:e[1][0])[:int(sys.argv[2]) if len(sys.argv)>2 else 25]: print(n,v)
