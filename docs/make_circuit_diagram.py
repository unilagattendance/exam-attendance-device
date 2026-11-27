#!/usr/bin/env python3
# Generates docs/circuit-diagram.svg from the project's pin map (firmware/config.py).
W, H = 1400, 1060
PX0, PX1 = 580, 820          # Pico body
STUB = 30                    # pin stub length
def ly(n): return 190 + (n - 1) * 33       # left pins 1..20, top to bottom
def ry(n): return 190 + (40 - n) * 33      # right pins 21..40, bottom to top
LEFT = {1:'GP0',2:'GP1',3:'GND',4:'GP2',5:'GP3',6:'GP4',7:'GP5',8:'GND',9:'GP6',10:'GP7',11:'GP8',12:'GP9',13:'GND',14:'GP10',15:'GP11',16:'GP12',17:'GP13',18:'GND',19:'GP14',20:'GP15'}
RIGHT = {21:'GP16',22:'GP17',23:'GND',24:'GP18',25:'GP19',26:'GP20',27:'GP21',28:'GND',29:'GP22',30:'RUN',31:'GP26',32:'GP27',33:'GND',34:'GP28',35:'ADC_VREF',36:'3V3(OUT)',37:'3V3_EN',38:'GND',39:'VSYS',40:'VBUS'}
USED_L = {1,2,6,7,8,9,14,15,16,17,18,19,20}
USED_R = {21,22,36,38,40}
C = dict(i2c='#1565c0', uart='#2e7d32', touch='#2e7d32', sw='#6a1b9a', ledg='#2e7d32', ledr='#c62828', buz='#ef6c00', v3='#c62828', gnd='#212121', v5='#ad1457', ink='#1f2937', quiet='#6b7280', line='#9ca3af', box='#f3f4f6')
out = []
A = out.append
def text(x, y, s, size=13, anchor='start', weight='400', fill=C['ink'], family='Inter, Segoe UI, Arial, sans-serif'):
    s = s.replace('&', '&amp;').replace('<', '&lt;')
    A(f"<text x='{x}' y='{y}' font-size='{size}' text-anchor='{anchor}' font-weight='{weight}' fill='{fill}' font-family='{family}'>{s}</text>")
def wire(pts, color, dash=False, w=2.4):
    d = 'M' + ' L'.join(f'{x} {y}' for x, y in pts)
    A(f"<path d='{d}' fill='none' stroke='{color}' stroke-width='{w}' stroke-linejoin='round' stroke-linecap='round'{' stroke-dasharray=\"7 5\"' if dash else ''}/>")
def dot(x, y, color): A(f"<circle cx='{x}' cy='{y}' r='4' fill='{color}'/>")
def tag(x, y, label, color, direction='right'):
    """Net label flag at (x,y). direction = which way it points away from the wire."""
    w = 12 + 7.6 * len(label); h = 22
    if direction == 'right':
        pts = f'{x},{y} {x+10},{y-h/2} {x+10+w},{y-h/2} {x+10+w},{y+h/2} {x+10},{y+h/2}'; tx = x + 10 + w / 2
    else:
        pts = f'{x},{y} {x-10},{y-h/2} {x-10-w},{y-h/2} {x-10-w},{y+h/2} {x-10},{y+h/2}'; tx = x - 10 - w / 2
    A(f"<polygon points='{pts}' fill='{color}' />")
    text(tx, y + 4.5, label, 12, 'middle', '700', '#ffffff')
def box(x, y, w, h, title, sub=None):
    A(f"<rect x='{x}' y='{y}' width='{w}' height='{h}' rx='10' fill='{C['box']}' stroke='{C['ink']}' stroke-width='1.6'/>")
    text(x + 14, y + 26, title, 15, weight='700')
    if sub: text(x + 14, y + 45, sub, 12, fill=C['quiet'])
def pinlabel(x, y, s, anchor='end'): text(x, y + 4.5, s, 12.5, anchor, '600')
def resistor(x0, y, x1, label, color):
    # zig-zag resistor between x0..x1 on a horizontal wire at y
    n = 6; seg = (x1 - x0) / (n + 2); pts = [(x0, y), (x0 + seg, y)]
    for i in range(n):
        pts.append((x0 + seg * (1.5 + i), y + (-9 if i % 2 == 0 else 9)))
    pts += [(x1 - seg, y), (x1, y)]
    wire(pts, color, w=2)
    text((x0 + x1) / 2, y - 16, label, 12, 'middle', '600')

A(f"<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 {W} {H}' width='{W}' height='{H}'>")
A(f"<rect width='{W}' height='{H}' fill='#ffffff'/>")
text(40, 46, 'UNILAG Attendance System — device circuit diagram', 24, weight='700')
text(40, 72, 'Raspberry Pi Pico WH with AS608 fingerprint sensor, 1.3" OLED, status LEDs, buzzer and 5-way switch · pin map from firmware/config.py', 14, fill=C['quiet'])

# ---- Pico ----------------------------------------------------------------
A(f"<rect x='{PX0}' y='150' width='{PX1-PX0}' height='{ly(20)-150+40}' rx='12' fill='#e8f5e9' stroke='#1b5e20' stroke-width='2'/>")
A(f"<rect x='{(PX0+PX1)/2-28}' y='132' width='56' height='26' rx='5' fill='#cfd8dc' stroke='#455a64' stroke-width='1.5'/>")
text((PX0+PX1)/2 - 36, 141, 'micro-USB', 12, 'end', fill=C['quiet'])
text((PX0+PX1)/2, ly(20) + 70, 'Raspberry Pi Pico WH', 15, 'middle', '700')
text((PX0+PX1)/2, ly(20) + 90, 'top view, USB at the top · pin numbers are physical pins', 12, 'middle', fill=C['quiet'])
for n, name in LEFT.items():
    y = ly(n); used = n in USED_L; col = C['ink'] if used else C['line']
    A(f"<line x1='{PX0-STUB}' y1='{y}' x2='{PX0}' y2='{y}' stroke='{col}' stroke-width='{2 if used else 1.2}'/>")
    text(PX0 + 10, y + 4.5, f'{n:>2}  {name}', 12, 'start', '700' if used else '400', C['ink'] if used else C['line'], 'Consolas, Menlo, monospace')
for n, name in RIGHT.items():
    y = ry(n); used = n in USED_R; col = C['ink'] if used else C['line']
    A(f"<line x1='{PX1}' y1='{y}' x2='{PX1+STUB}' y2='{y}' stroke='{col}' stroke-width='{2 if used else 1.2}'/>")
    text(PX1 - 10, y + 4.5, f'{name}  {n:>2}', 12, 'end', '700' if used else '400', C['ink'] if used else C['line'], 'Consolas, Menlo, monospace')
LX, RX = PX0 - STUB, PX1 + STUB    # wire ends at the Pico

# ---- Power bank ---------------------------------------------------------------
A(f"<rect x='{(PX0+PX1)/2-80}' y='92' width='160' height='0' />")
box(900, 96, 210, 58, 'USB power bank', '5 V into the micro-USB port')
wire([(900, 125), ((PX0+PX1)/2 + 28, 125), ((PX0+PX1)/2 + 28, 140)], C['v5'], w=3)

# ---- OLED (I2C0) ---------------------------------------------------------
OX = 130; box(OX, 98, 220, 142, '1.3" OLED (SSD1306)', '128 × 64 · I2C 0x3C')
pins = [('VDD', 158), ('GND', 186), ('SCK', ly(2)), ('SDA', ly(1))]
# order on the box edge, top to bottom: VDD, GND, SDA(pin1 row), SCK(pin2 row)
pins = [('VDD', 128), ('GND', 156), ('SDA', ly(1)), ('SCK', ly(2))]
for name, y in pins: pinlabel(OX + 220 - 10, y, name)
wire([(OX + 220, 128), (OX + 262, 128)], C['v3']); tag(OX + 262, 128, '3V3', C['v3'])
wire([(OX + 220, 156), (OX + 262, 156)], C['gnd']); tag(OX + 262, 156, 'GND', C['gnd'])
wire([(OX + 220, ly(1)), (LX, ly(1))], C['i2c']); text(470, ly(1) - 7, 'SDA → GP0', 12, 'middle', '600', C['i2c'])
wire([(OX + 220, ly(2)), (LX, ly(2))], C['i2c']); text(470, ly(2) + 18, 'SCK/SCL → GP1', 12, 'middle', '600', C['i2c'])

# ---- AS608 (UART1) ---------------------------------------------------------
AY = ly(4) - 26; box(OX, AY, 220, ly(10) - AY + 26, 'AS608 fingerprint sensor', 'UART · 57600 baud')
rows = [('V+ / VCC', ly(5)), ('RX', ly(6)), ('TX', ly(7)), ('GND', ly(8)), ('TOUCH', ly(9)), ('VA / 3.3VT', ly(10))]
for name, y in rows: pinlabel(OX + 210, y, name)
wire([(OX + 220, ly(5)), (OX + 262, ly(5))], C['v3']); tag(OX + 262, ly(5), '3V3', C['v3'])
wire([(OX + 220, ly(6)), (LX, ly(6))], C['uart']); text(505, ly(6) - 7, 'RX ← GP4', 12, 'middle', '600', C['uart'])
wire([(OX + 220, ly(7)), (LX, ly(7))], C['uart']); text(505, ly(7) + 18, 'TX → GP5', 12, 'middle', '600', C['uart'])
wire([(OX + 220, ly(8)), (LX, ly(8))], C['gnd'])
wire([(OX + 220, ly(9)), (LX, ly(9))], C['touch'], dash=True); text(470, ly(9) + 18, 'TOUCH → GP6 (optional)', 12, 'middle', '600', C['touch'])
wire([(OX + 220, ly(10)), (OX + 262, ly(10))], C['v3'], dash=True); tag(OX + 262, ly(10), '3V3', C['v3'])

# ---- 5-way switch -----------------------------------------------------------
SY = ly(14) - 52; box(OX, SY, 220, ly(18) - SY + 24, '5-way navigation switch', 'internal pull-ups · press = LOW')
for (name, n) in [('UP', 14), ('DOWN', 15), ('LEFT', 16), ('RIGHT', 17), ('COM', 18)]:
    pinlabel(OX + 210, ly(n), name)
    wire([(OX + 220, ly(n)), (LX, ly(n))], C['gnd'] if name == 'COM' else C['sw'])
text(470, ly(14) - 7, 'UP → GP10 · DOWN → GP11', 12, 'middle', '600', C['sw'])
text(470, ly(17) + 18, 'LEFT → GP12 · RIGHT → GP13', 12, 'middle', '600', C['sw'])
# MID (centre) leaves from the left edge to a net label
mid_y = ly(16)
text(OX + 12, mid_y + 4.5, 'MID', 12.5, 'start', '600')
wire([(OX, mid_y), (OX - 18, mid_y)], C['sw']); tag(OX - 18, mid_y, 'GP17', C['sw'], 'left')

# ---- LEDs ---------------------------------------------------------------------
def led(y, color, label, gp, above=True):
    # Pico pin -> resistor -> LED (anode right, cathode left) -> GND
    wire([(LX, y), (500, y)], color)
    resistor(420, y, 500, '330 Ω' if above else '', color)
    if not above: text(460, y + 26, '330 Ω', 12, 'middle', '600')
    wire([(420, y), (392, y)], color)
    # diode triangle pointing left (current flows from GPIO to GND)
    A(f"<polygon points='{392},{y-11} {392},{y+11} {372},{y}' fill='{color}' stroke='{color}'/>")
    A(f"<line x1='370' y1='{y-12}' x2='370' y2='{y+12}' stroke='{color}' stroke-width='3'/>")
    A(f"<path d='M382 {y-16} l8 -10 M388 {y-15} l8 -10' stroke='{color}' stroke-width='1.6'/>" if above else f"<path d='M382 {y+16} l8 10 M388 {y+15} l8 10' stroke='{color}' stroke-width='1.6'/>")
    wire([(370, y), (330, y)], C['gnd']); tag(330, y, 'GND', C['gnd'], 'left')
    text(262, y + 4.5, label, 12, 'end', '600', color)
led(ly(19), C['ledg'], 'green LED · GP14', 'GP14')
led(ly(20), C['ledr'], 'red LED · GP15', 'GP15', above=False)
# the red LED row is offset 20 below pin 20 for label room: bend into pin 20
A(f"<rect x='0' y='0' width='0' height='0'/>")

# ---- Right side: power pins ------------------------------------------------------
wire([(RX, ry(40)), (RX + 40, ry(40))], C['v5']); tag(RX + 40, ry(40), '5V (VBUS)', C['v5'])
wire([(RX, ry(38)), (RX + 40, ry(38))], C['gnd']); tag(RX + 40, ry(38), 'GND', C['gnd'])
wire([(RX, ry(36)), (RX + 40, ry(36))], C['v3']); tag(RX + 40, ry(36), '3V3', C['v3'])
text(RX + 40, ry(36) + 34, '3V3(OUT) powers the sensor, OLED and switch', 12, fill=C['quiet'])
text(RX + 40, ry(36) + 51, '(about 300 mA available)', 12, fill=C['quiet'])
# GP17 <- switch MID
wire([(RX, ry(22)), (RX + 40, ry(22))], C['sw']); tag(RX + 40, ry(22), 'SW MID', C['sw'])

# ---- Buzzer driver on GP16 (pin 21) ---------------------------------------------------
by = ry(21)
wire([(RX, by), (RX + 40, by)], C['buz'])
resistor(RX + 40, by, RX + 130, '', C['buz']); text(RX + 85, by + 26, '1 kΩ', 12, 'middle', '600')
bx = RX + 190   # transistor base point
wire([(RX + 130, by), (bx, by)], C['buz'])
A(f"<circle cx='{bx+22}' cy='{by}' r='30' fill='none' stroke='{C['ink']}' stroke-width='1.6'/>")
A(f"<line x1='{bx}' y1='{by-17}' x2='{bx}' y2='{by+17}' stroke='{C['ink']}' stroke-width='3'/>")
A(f"<line x1='{bx}' y1='{by-7}' x2='{bx+26}' y2='{by-26}' stroke='{C['ink']}' stroke-width='2'/>")
A(f"<line x1='{bx}' y1='{by+7}' x2='{bx+26}' y2='{by+26}' stroke='{C['ink']}' stroke-width='2'/>")
A(f"<polygon points='{bx+26},{by+26} {bx+14},{by+23} {bx+21},{by+14}' fill='{C['ink']}'/>")
text(bx + 62, by + 4, 'NPN (2N2222 / BC547)', 12, weight='600')
text(bx + 62, by + 21, 'B ← 1 kΩ ← GP16', 12, fill=C['quiet'])
# collector up to buzzer, buzzer + to 5V
cx = bx + 26
wire([(cx, by - 26), (cx, by - 70)], C['buz'])
A(f"<circle cx='{cx}' cy='{by-92}' r='22' fill='#fff3e0' stroke='{C['buz']}' stroke-width='2'/>")
text(cx, by - 87, 'BZ', 13, 'middle', '700', C['buz'])
text(cx + 32, by - 100, 'active buzzer', 12, weight='600')
text(cx + 32, by - 84, '+ to 5 V, − to collector', 12, fill=C['quiet'])
wire([(cx, by - 114), (cx, by - 140)], C['v5']); tag(cx, by - 140, '5V (VBUS)', C['v5'])
wire([(cx, by + 26), (cx, by + 62)], C['gnd']); tag(cx, by + 62, 'GND', C['gnd'])

# ---- Notes -------------------------------------------------------------------------
NX, NY = 900, 196
A(f"<rect x='{NX}' y='{NY+190}' width='470' height='262' rx='10' fill='#fffbeb' stroke='#d97706' stroke-width='1.4'/>")
notes = ['Notes', '• All GPIO signals are 3.3 V. Never connect 5 V to a GPIO pin.',
         '• Net labels with the same name (3V3, GND, 5V, GP17) are connected.',
         '• Dashed wires are only for 6-wire AS608 modules; to use TOUCH,',
         '   set FP_TOUCH_PIN = 6 in config.py.',
         '• Cross-over: sensor TX goes to Pico RX (GP5),',
         '   and sensor RX goes to Pico TX (GP4).',
         '• I2C runs at 100 kHz (I2C_FREQ in config.py).',
         '• Check the wire colours of your AS608 against its datasheet;',
         '   they are not standard between sellers.']
for i, s in enumerate(notes):
    text(NX + 16, NY + 216 + i * 25, s, 14 if i == 0 else 12.5, weight='700' if i == 0 else '400')
# ---- Legend ----------------------------------------------------------------------------
LYY = 980
for i, (lab, col, dash) in enumerate([('I2C (OLED)', C['i2c'], False), ('UART (sensor)', C['uart'], False), ('optional', C['touch'], True), ('switch', C['sw'], False), ('buzzer', C['buz'], False), ('3.3 V', C['v3'], False), ('5 V', C['v5'], False), ('ground', C['gnd'], False)]):
    x = 40 + i * 165
    wire([(x, LYY), (x + 36, LYY)], col, dash)
    text(x + 46, LYY + 4.5, lab, 12.5)
text(40, 1030, 'Source: github.com/unilagattendance/exam-attendance-device · firmware/config.py', 12, fill=C['quiet'])
A('</svg>')
open('/home/user/exam-attendance-device/docs/circuit-diagram.svg', 'w').write('\n'.join(out))
print('ok')
