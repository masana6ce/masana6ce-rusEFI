"""Dependency-free 3D surface visualization for 16x16 ECU maps.

Only renders the data. No ECU write and no configuration changes occur here.
The two-dimensional table retains original ascending ECU indices; its row
positions are reversed visually to put the highest load at the top.
"""
import math


def display_grid_row(data_row, row_count=16):
    """Tk table row 0 is headers; high load values appear at the top."""
    if not (0 <= data_row < row_count):
        raise ValueError('行番号が範囲外です')
    return row_count - data_row


def _blend(c1, c2, t):
    return tuple(round(a + (b-a)*t) for a, b in zip(c1,c2))


def surface_color(fraction):
    """Blue/teal/yellow/orange palette using the current map's value range."""
    t = min(1.0,max(0.0,fraction))
    colors=[(48,109,183),(83,169,167),(220,202,97),(213,110,64)]
    i=min(2,int(t*3))
    a=_blend(colors[i],colors[i+1],t*3-i)
    return '#%02x%02x%02x' % a


class Surface3D:
    def __init__(self, x_axis, y_axis, values, width=900, height=600,
                 azimuth=-43., elevation=34., zoom=1.):
        self.x=list(x_axis)
        self.y=list(y_axis)
        self.values=values
        self.width=max(240,int(width))
        self.height=max(220,int(height))
        self.zoom=zoom
        self.azimuth=math.radians(azimuth)
        self.elevation=math.radians(elevation)
        if (len(self.x)!=16 or len(self.y)!=16 or len(values)!=16 or
                any(len(row)!=16 for row in values) or
                not self.x[0]<self.x[-1] or not self.y[0]<self.y[-1]):
            raise ValueError('16×16マップと昇順の軸が必要です')
        nums=[v for row in values for v in row]
        if not all(math.isfinite(v) for v in nums):
            raise ValueError('マップに不正な値があります')
        self.vmin=min(nums)
        self.vmax=max(nums)
        self.vrange=max(0.1,self.vmax-self.vmin)
        self.positions={}
        self._setup_projection()

    def _unit(self, x, y, v):
        xnorm = 2*(x-self.x[0])/(self.x[-1]-self.x[0])-1
        ynorm = 2*(y-self.y[0])/(self.y[-1]-self.y[0])-1
        znorm = max(0.0,(v-self.vmin)/self.vrange)*1.4
        return xnorm,ynorm,znorm

    def _project_raw(self, x, y, z):
        ca,sa=math.cos(self.azimuth),math.sin(self.azimuth)
        ce,se=math.cos(self.elevation),math.sin(self.elevation)
        h=x*ca+y*sa
        depth=-x*sa+y*ca
        vert=-(depth*se+z*ce)
        camera_depth=depth*ce-z*se
        return h,vert,camera_depth

    def _setup_projection(self):
        raw=[]
        for r in range(16):
            for c in range(16):
                raw.append(self._project_raw(*self._unit(self.x[c],self.y[r],self.values[r][c])))
        for x in (self.x[0],self.x[-1]):
            for y in (self.y[0],self.y[-1]):
                for z in (self.vmin, self.vmax):
                    raw.append(self._project_raw(*self._unit(x,y,z)))
        minx,maxx=min(p[0] for p in raw),max(p[0] for p in raw)
        miny,maxy=min(p[1] for p in raw),max(p[1] for p in raw)
        available_w=max(100,self.width-172)
        available_h=max(100,self.height-148)
        self.scale=min(available_w/max(.1,maxx-minx),available_h/max(.1,maxy-miny))*self.zoom
        # Keep the center of the surface away from the legend and top heading.
        self.cx=self.width*.48 - .5*(maxx+minx)*self.scale
        self.cy=self.height*.54 - .5*(maxy+miny)*self.scale
        for r in range(16):
            for c in range(16):
                self.positions[r,c]=self.project(self.x[c],self.y[r],self.values[r][c])

    def project(self,x,y,v):
        a,b,d=self._project_raw(*self._unit(x,y,v))
        return self.cx+a*self.scale,self.cy+b*self.scale,d

    def nearest_vertex(self,sx,sy,max_dist=19):
        best=None
        best_dist=max_dist**2
        for key,(x,y,_) in self.positions.items():
            dist=(x-sx)**2+(y-sy)**2
            if dist<=best_dist:
                best_dist=dist
                best=key
        return best

    def draw(self,canvas,selected, current_rpm=None,current_load=None,
             weights=None,z_title='VE',load_title='MAP (kPa)'):
        tags='surface3d'
        canvas.delete(tags)
        col_axes='#536477'
        face_mesh='#607285'
        # Ground axes, distinct from ECU write logic.
        p0=self.project(self.x[0],self.y[0],self.vmin)
        px=self.project(self.x[-1],self.y[0],self.vmin)
        py=self.project(self.x[0],self.y[-1],self.vmin)
        pz=self.project(self.x[0],self.y[0],self.vmax)
        for a,b in ((p0,px),(p0,py),(p0,pz)):
            canvas.create_line(a[:2],b[:2],fill=col_axes,width=2,tags=tags)
        # Painter's ordering: far faces first, nearer faces last.
        faces=[]
        for r in range(15):
            for c in range(15):
                corners=[(r,c),(r,c+1),(r+1,c+1),(r+1,c)]
                pts=[self.positions[key] for key in corners]
                value=sum(self.values[rr][cc] for rr,cc in corners)/4
                depth=sum(p[2] for p in pts)/4
                faces.append((depth,pts,value))
        for _,pts,value in sorted(faces,key=lambda t:t[0],reverse=True):
            flat=[coordinate for p in pts for coordinate in p[:2]]
            fill=surface_color((value-self.vmin)/self.vrange)
            canvas.create_polygon(flat,fill=fill,outline=face_mesh,width=.7,tags=tags)

        # Display only a few axis ticks so numerical labels remain legible.
        for idx in (0,4,8,12,15):
            x,y,_=self.project(self.x[idx],self.y[0],self.vmin)
            canvas.create_text(x,y+14,text=f'{self.x[idx]:g}',font=('Segoe UI',9),
                               fill='#33465a',tags=tags)
            x,y,_=self.project(self.x[0],self.y[idx],self.vmin)
            canvas.create_text(x-27,y,text=f'{self.y[idx]:g}',font=('Segoe UI',9),
                               fill='#33465a',tags=tags)
        self._axis_title(canvas, px[0],px[1]+28,'RPM')
        self._axis_title(canvas, py[0]-30,py[1]-18,load_title)
        self._axis_title(canvas, pz[0]-13,pz[1]-20,z_title)

        # Mark the selected control point and the four weighting points.
        weights=weights or {}
        for (r,c),weight in weights.items():
            if (r,c) not in self.positions:
                continue
            x,y,_=self.positions[r,c]
            radius=3+3*max(0,min(1,weight))
            canvas.create_oval(x-radius,y-radius,x+radius,y+radius,
                               fill='#f8ffff',outline='#0052b4',width=2,tags=tags)
        sr,sc=selected
        if (sr,sc) in self.positions:
            sx,sy,_=self.positions[sr,sc]
            canvas.create_oval(sx-7,sy-7,sx+7,sy+7,fill='#f6a23e',outline='#9f3b0e',width=2,tags=tags)
            canvas.create_text(sx+9,sy-11,text=f'{self.values[sr][sc]:g}',
                               fill='#703607',anchor='sw',font=('Segoe UI',10,'bold'),tags=tags)
        # Interpolate surface height for the real-time point; clamp to chart.
        if current_rpm is not None and current_load is not None and weights:
            value=sum(self.values[r][c]*w for (r,c),w in weights.items())
            rpm=max(self.x[0],min(self.x[-1],current_rpm))
            load=max(self.y[0],min(self.y[-1],current_load))
            x,y,_=self.project(rpm,load,value)
            ground=self.project(rpm,load,self.vmin)
            canvas.create_line(x,y,*ground[:2],fill='#a326bc',width=1,dash=(3,3),tags=tags)
            canvas.create_oval(x-7,y-7,x+7,y+7,fill='#fff45c',outline='#8924b1',width=3,tags=tags)
            canvas.create_text(x+10,y-12,text=f'{value:.1f}',
                               fill='#53106e',anchor='sw',font=('Segoe UI',10,'bold'),tags=tags)

        canvas.create_text(15,15,text=f'3D   {z_title}',anchor='nw',fill='#203b56',
                           font=('Segoe UI',13,'bold'),tags=tags)
        canvas.create_text(15,41,text='ドラッグ：回転   ホイール：拡大   点をクリック：選択',
                           anchor='nw',fill='#587083',font=('Segoe UI',9),tags=tags)
        canvas.create_text(15,self.height-16,
                           text='橙：選択セル   黄：現在位置   青丸：補間に使うセル',
                           anchor='sw',fill='#405a6c',font=('Segoe UI',10),tags=tags)
        # Mini color scale at top right.
        x0=self.width-90
        for i in range(7):
            frac=i/6
            y0=90+(6-i)*19
            canvas.create_rectangle(x0,y0,x0+12,y0+19,
                                    fill=surface_color(frac),outline='',tags=tags)
        canvas.create_text(x0-7,82,text=f'{self.vmax:.1f}',anchor='e',fill='#425970',tags=tags)
        canvas.create_text(x0-7,218,text=f'{self.vmin:.1f}',anchor='e',fill='#425970',tags=tags)

    @staticmethod
    def _axis_title(canvas,x,y,title):
        canvas.create_text(x,y,text=title,fill='#263d55',
                           font=('Segoe UI',10,'bold'),tags='surface3d')
