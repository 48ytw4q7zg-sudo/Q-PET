"""Build the Cubism texture, motion and expression files from the shipped artwork."""
import json
from pathlib import Path
from PIL import Image

root = Path(__file__).resolve().parents[1]
output = root / 'model'
for sub in ('textures', 'motions', 'expressions'):
    (output / sub).mkdir(parents=True, exist_ok=True)

def save(name, obj):
    (output / name).write_text(json.dumps(obj, ensure_ascii=False, indent=2)+'\n', encoding='utf-8', newline='\n')

def cell(sheet, row, col):
    return sheet.crop((col*192, row*208, (col+1)*192, (row+1)*208))

with Image.open(root/'art/gestures.webp') as gestures, Image.open(root/'pets/q-pet/spritesheet.webp') as native:
    tiles = [cell(native, 0, 0), *[cell(gestures, row, col) for row in range(8) for col in range(4)]]
texture = Image.new('RGBA', (1024, 2048))
for index, sprite in enumerate(tiles):
    texture.paste(sprite, (index%5*192, index//5*208))
texture.save(output/'textures/q-pet.png', optimize=True)

groups = {}
def motion(name, curves, duration, loop):
    channels = []
    for param, points in curves.items():
        segments = [*points[0]]
        for time, value in points[1:]:
            segments.extend([0, time, value])
        channels.append(dict(Target='Parameter', Id=param, Segments=segments))
    points = sum(len(v) for v in curves.values())
    metadata = dict(Duration=duration, Fps=30, Loop=loop, AreBeziersRestricted=True,
                    CurveCount=len(channels), TotalSegmentCount=points-len(channels), TotalPointCount=points,
                    UserDataCount=0, TotalUserDataSize=0)
    filename = 'motions/'+name+'.motion3.json'
    save(filename, dict(Version=3, Meta=metadata, Curves=channels))
    groups[name] = [dict(File=filename, FadeInTime=.15, FadeOutTime=.15)]

motion('Idle', {'ParamBreath':[(0,0),(1.2,1),(2.4,0)], 'ParamTail':[(0,-.4),(1.2,.4),(2.4,-.4)]}, 2.4, True)
gestures = ('Doze','Stretch','Coffee','Inspect','Snack','Blush','Cube','Surprise')
for i, name in enumerate(gestures):
    first = 1+i*4
    times = (0,.20,.42,.68,.9,1.16,1.4)
    motion(name, {'ParamPose':list(zip(times,(first,first+1,first+2,first+3,first+2,first+1,first))),
                  'ParamBreath':[(0,0),(.7,.6),(1.4,0)]}, 1.4, False)
for alias, source in {'Working':'Inspect','Waiting':'Coffee','Completed':'Blush','Failed':'Surprise','Pat':'Blush','Feed':'Snack','CheckIn':'Stretch'}.items():
    groups[alias] = groups[source]

expressions = []
for name, param, value in [('curious','ParamAngleX',4),('proud','ParamAngleY',8),('sleepy','ParamAngleY',-8)]:
    filename = 'expressions/'+name+'.exp3.json'
    save(filename,dict(Type='Live2D Expression',FadeInTime=.24,FadeOutTime=.3,Parameters=[dict(Id=param,Value=value,Blend='Add')]))
    expressions.append(dict(Name=name,File=filename))
save('q-pet.model3.json',dict(Version=3,FileReferences=dict(Moc='q-pet.moc3',Textures=['textures/q-pet.png'],
    Motions=groups,Expressions=expressions),Groups=[],HitAreas=[dict(Id='Pose00',Name='Body')]))
