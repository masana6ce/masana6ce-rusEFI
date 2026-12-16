"""Quicktuner for rusEFI v0.8.13. Space-key live snapshot and compact controls."""
import math
import threading
import tkinter as tk
from tkinter import ttk, messagebox
from pathlib import Path
from ecu_link import ECU, Definition, ProtocolError, Field
from ini_manager import find_ini, data_directory
from msq_backup import save_before_burn
from port_probe import scan_ports
from surface_view import Surface3D, display_grid_row

# UI attention thresholds only; these do not change any ECU control or protection.
COOLANT_ALERT_C = 95.0
INTAKE_ALERT_C = 55.0
LIVE_NORMAL_FG = "#202020"
LIVE_ALERT_FG = "#c21f28"
SNAPSHOT_FG = "#235b85"


class App:
    def __init__(self, root):
        self.root = root
        root.title('Quicktuner for rusEFI 0.8.13')
        # Keep the window at the upper left. The table itself now scrolls.
        sw, sh = root.winfo_screenwidth(), root.winfo_screenheight()
        root.geometry(f'{min(1310, max(900, sw-100))}x{min(950, max(620, sh-75))}+0+0')
        root.minsize(min(930,sw), min(590,sh))
        self.ecu = self.definition = None
        self.baseline_page0 = None
        self.snapshot_ini = None
        self.snapshot_signature = None
        self.storage_root = None
        self.ini_source = None
        self.load_axis_unverified = False
        self.x = self.y = self.values = None
        self.sel = (0, 0)
        self.history = []
        self.cells = []
        self.editor = None
        self.live_point = self.live_rpm = self.live_map = None
        self.interp_cells = set()
        self.interp_weights = {}
        # Integrated mode uses large fixed cells; standalone mode fits 16 columns.
        # The RPM and load scales remain frozen in either display mode.
        self.table_label_width = 92
        self.table_header_height = 40
        self.table_cell_width = 144
        self.table_cell_height = 100
        self.table_content_width = 16 * self.table_cell_width
        self.table_content_height = 16 * self.table_cell_height
        self.table_scroll_saved = (0.0, 0.0)
        self.mode = 'fuel'
        self.display_mode = 'fuel'  # 'combined' preserves self.mode as the edit target
        self.edit_target = tk.StringVar(value='fuel')
        self.tables = {}
        self.ignition_mode_ok = False
        self.afr_mode_ok = False
        self.mode_buttons = {}
        self.view3d = False
        self.view_button = None
        self.surface = None
        self.surface_azim = -43.0
        self.surface_elev = 34.0
        self.surface_zoom = 1.0
        self.drag_origin = None
        self.drag_last = None
        self.dragging = False
        self.editor_window = None
        self.dirty = False
        self.locked = True
        self.poll_id = None
        self.scanning = False
        self.auto_retry_id = None
        self.connection_in_progress = False
        self.scan_results = []
        self.step = tk.StringVar(value='1.0')
        self.last_non_afr_step = self.step.get()
        self.afr_step_fixed = False
        self.burn_button = None
        self.port = tk.StringVar()
        self.state = tk.StringVar(value='ECU未接続。キーON・エンジン停止で接続してください。')
        self.status = tk.StringVar(value='ECUから燃料・点火・目標AFRマップを取得します。')
        self.rpm_text = tk.StringVar(value='—')
        self.map_text = tk.StringVar(value='—')
        self.timing_text = tk.StringVar(value='—')
        self.coolant_text = tk.StringVar(value='—')
        self.tps_text = tk.StringVar(value='—')
        self.intake_text = tk.StringVar(value='—')
        self.measured_afr_text = tk.StringVar(value='—')

        link = ttk.Frame(root, padding=(10,3))
        link.pack(fill='x')
        ttk.Label(link, text='ECU:').pack(side='left')
        ttk.Label(link, textvariable=self.port, width=10).pack(side='left', padx=(3,16))
        # Compact map buttons preserve vertical space for the snapshot.
        for key, title in (('fuel','F1 燃料 VE'), ('ignition','F2 点火時期'), ('afr','F3 目標 AFR'), ('combined','F4 統合表示')):
            b=tk.Button(link, text=title, width=10, height=1,
                        command=lambda key=key:self.switch_mode(key),
                        font=('Segoe UI',9,'bold'), relief='raised', bd=1,
                        takefocus=False)
            b.pack(side='left', padx=2)
            self.mode_buttons[key]=b
        self._paint_mode_buttons()
        self.burn_button = ttk.Button(link, text='Burn（エンジン停止中）', command=self.burn, state='disabled')
        self.burn_button.pack(side='right', padx=3)

        # Separate edit controls from the map selection bar so Burn remains visible.
        editbar = ttk.Frame(root, padding=(10, 2)); editbar.pack(fill='x')
        ttk.Label(editbar, text='変更幅').pack(side='left', padx=(0,4))
        self.step_combo = ttk.Combobox(editbar, textvariable=self.step,
                                       values=('0.1','0.5','1.0','2.0','5.0'),
                                       width=5, state='readonly')
        self.step_combo.pack(side='left')
        self.step_combo.bind('<<ComboboxSelected>>', self._record_step, add='+')
        ttk.Button(editbar, text='U / X 増加', command=lambda:self.adjust(+1)).pack(side='left', padx=(10,3))
        ttk.Button(editbar, text='D / Z 減少', command=lambda:self.adjust(-1)).pack(side='left', padx=3)
        ttk.Button(editbar, text='元に戻す', command=self.undo).pack(side='left', padx=3)
        ttk.Button(editbar, text='Space：現在位置', command=self.jump).pack(side='left', padx=(12,3))
        self.view_button = tk.Button(editbar, text='F5：3D表示', width=10, height=1,
                                     font=('Segoe UI', 9, 'bold'), bd=1, takefocus=False,
                                     command=self.toggle_3d, bg='#d6e8ff', activebackground='#bad6ff')
        self.view_button.pack(side='left', padx=3)

        # A radio button is the only target selector in the combined view.
        # Alt+V / Alt+I / Alt+A works regardless of keyboard focus.
        target_row = ttk.Frame(root, padding=(12, 2))
        target_row.pack(fill='x')
        ttk.Label(target_row, text='編集対象：').pack(side='left')
        self.target_radios = {}
        for key, label in (('fuel', 'VE (Alt+V)'), ('ignition', '点火 (Alt+I)'), ('afr', '目標AFR (Alt+A)')):
            rb = ttk.Radiobutton(target_row, text=label, value=key,
                                 variable=self.edit_target, command=self._on_target_radio)
            rb.pack(side='left', padx=(2, 18))
            self.target_radios[key] = rb
        ttk.Label(target_row, text='統合表示では選んだ1種類だけをU/X・D/Z・数字で編集',
                  foreground='#235b85').pack(side='left')

        self._wrapping_label(root, textvariable=self.state, padding=(12,4), foreground='#064b78')
        # Labels above large values reduce width; wrap into two rows if needed.
        self.gauges = ttk.Frame(root, padding=(10,2)); self.gauges.pack(fill='x')
        self.live_value_labels = {}
        self.snapshot_value_labels = {}
        self.live_variables = {}
        self.live_sample_ready = False
        self.live_items = []
        self.live_columns = 0
        for key, title, variable in (
                ('rpm', 'RPM', self.rpm_text),
                ('map', 'MAP kPa', self.map_text),
                ('timing', '点火 °BTDC', self.timing_text),
                ('tps', 'TPS %', self.tps_text),
                ('measured_afr', '実測 AFR', self.measured_afr_text),
                ('coolant', '水温 ℃', self.coolant_text),
                ('intake', '吸気温 ℃', self.intake_text)):
            item = ttk.Frame(self.gauges)
            ttk.Label(item, text=title, font=('Segoe UI', 9)).pack()
            val = ttk.Label(item, textvariable=variable, font=('Segoe UI', 12, 'bold'),
                            width=6, anchor='center', foreground=LIVE_NORMAL_FG)
            val.pack()
            held = ttk.Label(item, text='—', font=('Segoe UI', 10, 'bold'),
                             width=6, anchor='center', foreground=SNAPSHOT_FG)
            held.pack()
            self.live_items.append(item)
            self.live_value_labels[key] = val
            self.snapshot_value_labels[key] = held
            self.live_variables[key] = variable
        self._layout_live_gauges(10000)
        self.gauges.bind('<Configure>', lambda e: self._layout_live_gauges(e.width))
        self._wrapping_label(root, text='ライブ表示：上＝現在値／下（青）＝Space時の固定値　|　Space：現在セル＋値を保持 ／ 矢印：セル移動 ／ Shift＋ホイール：左右移動 ／ Alt+V・I・A：編集対象 ／ U・X：増加 ／ D・Z：減少 ／ 数字・Enter：入力 ／ Ctrl+Z：戻す', padding=(12,3))

        wrap = ttk.Frame(root, padding=(8,4)); wrap.pack(fill='both', expand=True)
        # Excel-style frozen panes: corner stays fixed; RPM scrolls on X only;
        # load scrolls on Y only; data body scrolls in both directions.
        self.map_pane = ttk.Frame(wrap)
        self.map_pane.pack(fill='both', expand=True)
        self.map_pane.grid_rowconfigure(1, weight=1)
        self.map_pane.grid_columnconfigure(1, weight=1)
        self.corner_label = tk.Label(self.map_pane, text='kPa / rpm',
                                     relief='ridge', bg='#dbe4ef',
                                     font=('Segoe UI',12,'bold'))
        self.corner_label.grid(row=0,column=0,sticky='nsew')
        self.rpm_canvas = tk.Canvas(self.map_pane, height=self.table_header_height,
                                    background='#dbe4ef', highlightthickness=0)
        self.rpm_canvas.grid(row=0,column=1,sticky='ew')
        self.load_canvas = tk.Canvas(self.map_pane, width=self.table_label_width,
                                     background='#dbe4ef', highlightthickness=0)
        self.load_canvas.grid(row=1,column=0,sticky='ns')
        self.canvas = tk.Canvas(self.map_pane, background='#f6f7fa', highlightthickness=0)
        self.canvas.grid(row=1,column=1,sticky='nsew')
        self.rpm_frame = ttk.Frame(self.rpm_canvas)
        self.rpm_window = self.rpm_canvas.create_window((0,0),anchor='nw',window=self.rpm_frame)
        self.load_frame = ttk.Frame(self.load_canvas)
        self.load_window = self.load_canvas.create_window((0,0),anchor='nw',window=self.load_frame)
        # No scrollbar controls; arrow-key navigation and mouse wheel pan the table.
        self.gridframe = ttk.Frame(self.canvas)
        self.grid_window = self.canvas.create_window((0,0), anchor='nw', window=self.gridframe)
        self.canvas.bind('<Configure>', self._on_canvas_configure)
        self.canvas.bind('<ButtonPress-1>', self._surface_mouse_down)
        self.canvas.bind('<B1-Motion>', self._surface_mouse_move)
        self.canvas.bind('<ButtonRelease-1>', self._surface_mouse_up)
        self.canvas.bind('<MouseWheel>', self._surface_wheel)
        self.canvas.bind('<Button-4>', lambda e:self._surface_zoom(1))
        self.canvas.bind('<Button-5>', lambda e:self._surface_zoom(-1))
        self._wrapping_label(root, textvariable=self.status, padding=(9,4))

        root.bind_class('TButton','<KeyPress-space>', self.jump_event)
        root.bind_class('TRadiobutton','<KeyPress-space>', self.jump_event)
        root.bind_class('TButton','<KeyRelease-space>', lambda e:'break')
        root.bind_class('TRadiobutton','<KeyRelease-space>', lambda e:'break')
        root.bind('<KeyPress-space>',self.jump_event)
        for letter, target in (('v','fuel'), ('i','ignition'), ('a','afr')):
            for case in (letter,letter.upper()):
                root.bind_all('<Alt-KeyPress-'+case+'>',
                              lambda event, target=target:self.hotkey_target(event,target), add='+')
        for k,s in [('u',1),('U',1),('x',1),('X',1),('d',-1),('D',-1),('z',-1),('Z',-1)]:
            root.bind('<KeyPress-'+k+'>', lambda e,s=s:self.key_adjust(e,s))
        root.bind_all('<Control-z>', self.undo_event, add='+')
        root.bind_all('<Control-Z>', self.undo_event, add='+')
        for key,dr,dc in [('Left',0,-1),('Right',0,1),('Up',-1,0),('Down',1,0)]:
            root.bind('<'+key+'>', lambda e,dr=dr,dc=dc:self.navigate(dr,dc))
        # One-touch map selection, independent of the edit-target radio buttons.
        # F2 previously opened the numeric editor. Direct numeric entry and Enter
        # now cover that operation; the old F2 binding must not coexist.
        for key, target in (('F1','fuel'), ('F2','ignition'),
                            ('F3','afr'), ('F4','combined')):
            root.bind('<'+key+'>',
                      lambda event, target=target:self.function_map(event,target))
        root.bind('<F5>', self.function_view)
        root.bind('<Return>', self.function_edit)
        root.bind('<KeyPress>',self.number_start,add='+')
        root.bind_all('<MouseWheel>', self._table_mousewheel, add='+')
        root.bind_all('<Button-4>', self._table_linux_wheel, add='+')
        root.bind_all('<Button-5>', self._table_linux_wheel, add='+')
        root.protocol('WM_DELETE_WINDOW',self.close)
        self.root.after(120, self.refresh_ports)

    def _wrapping_label(self, parent, **kwargs):
        label = ttk.Label(parent, **kwargs)
        label.pack(fill='x')
        def resize(event):
            width = max(40, event.width - 28)
            if str(label.cget('wraplength')) != str(width):
                label.configure(wraplength=width)
        label.bind('<Configure>', resize)
        return label

    def _layout_live_gauges(self, width):
        cell = max(item.winfo_reqwidth() for item in self.live_items) + 12
        available = max(1, width - 20)
        count = len(self.live_items)
        fit = max(1, min(count, available // cell))
        # Prefer balanced rows (4+3) over a nearly empty second row.
        columns = min(fit, (count + 1) // 2) if fit < count else count
        if columns == self.live_columns:
            return
        self.live_columns = columns
        for i in range(count):
            self.gauges.grid_columnconfigure(i, weight=0, uniform='')
        for i in range(columns):
            self.gauges.grid_columnconfigure(i, weight=1, uniform='live')
        for i, item in enumerate(self.live_items):
            item.grid(row=i // columns, column=i % columns, sticky='nsew', padx=6, pady=1)

    def function_map(self, event, target):
        """F1..F4: choose display map; do not discard in-progress input."""
        if self.editor:
            self.status.set('数値入力中です。Enterで確定するかEscで取り消してからマップを切り替えてください。')
            return 'break'
        self.switch_mode(target)
        return 'break'

    def function_view(self, event):
        """F5: toggle 2D/3D without changing the current edit target."""
        if self.editor:
            self.status.set('数値入力中です。Enterで確定するかEscで取り消してください。')
            return 'break'
        self.toggle_3d()
        return 'break'

    def function_edit(self, event):
        """Enter replaces the old F2 shortcut for editing the selected cell."""
        if self.editor or isinstance(event.widget, (tk.Entry, ttk.Entry, ttk.Combobox)):
            return None  # editor handles Return itself
        if self.values is None:
            return None
        return self.edit()

    def toggle_3d(self):
        if self.editor:
            self.cancel_edit()
        if not self.view3d:
            self.table_scroll_saved = (self.canvas.xview()[0], self.canvas.yview()[0])
        self.view3d = not self.view3d
        self.view_button.configure(text=('F5：2D統合へ' if self.display_mode == 'combined' else 'F5：2D表へ') if self.view3d else 'F5：3D表示',
                                   bg='#b7d6fb' if self.view3d else '#d6e8ff')
        self._sync_view()
        self.paint()
        self.root.focus_set()

    def _sync_view(self):
        if self.view3d:
            # Hide the scale panes only in 3D; let the surface use the full map area.
            self.corner_label.grid_remove()
            self.rpm_canvas.grid_remove()
            self.load_canvas.grid_remove()
            self.canvas.grid_forget()
            self.canvas.grid(row=0,column=0,rowspan=2,columnspan=2,sticky='nsew')
            self.canvas.itemconfigure(self.grid_window, state='hidden')
            # In 3D, render at viewport origin, not at the table's scroll offset.
            self.canvas.xview_moveto(0)
            self.canvas.yview_moveto(0)
            self.canvas.configure(background='#f7f9fc')
            self.canvas.configure(scrollregion=(0, 0, max(1,self.canvas.winfo_width()),
                                                 max(1,self.canvas.winfo_height())))
            self.render_surface()
        else:
            self.canvas.grid_forget()
            self.canvas.grid(row=1,column=1,sticky='nsew')
            self.corner_label.grid()
            self.rpm_canvas.grid()
            self.load_canvas.grid()
            self.canvas.delete('surface3d')
            self.canvas.itemconfigure(self.grid_window, state='normal')
            self.canvas.configure(background='#f6f7fa')
            self._fit_grid()
            self.canvas.xview_moveto(self.table_scroll_saved[0])
            self.canvas.yview_moveto(self.table_scroll_saved[1])
            self._sync_axis_scroll()
            self.root.after_idle(self._ensure_selected_visible)

    def _on_canvas_configure(self, event=None):
        if self.view3d:
            self.render_surface()
        else:
            self._fit_grid(event)

    def render_surface(self):
        if not self.view3d:
            return
        self.canvas.delete('surface3d')
        if self.values is None or not self.x or not self.y:
            return
        self.surface = Surface3D(
            x_axis=self.x, y_axis=self.y, values=self.values,
            width=max(300,self.canvas.winfo_width()),
            height=max(250,self.canvas.winfo_height()),
            azimuth=self.surface_azim, elevation=self.surface_elev,
            zoom=self.surface_zoom,
        )
        self.surface.draw(
            self.canvas, selected=self.sel, current_rpm=self.live_rpm,
            current_load=self.live_map if self.interp_weights else None,
            weights=self.interp_weights, z_title=self._mode_label(),
            load_title='負荷生値' if self.load_axis_unverified else 'MAP (kPa)',
        )

    def _surface_mouse_down(self, event):
        if not self.view3d:
            return
        self.drag_origin = (event.x, event.y)
        self.drag_last = (event.x, event.y)
        self.dragging = False

    def _surface_mouse_move(self, event):
        if not self.view3d or self.drag_last is None:
            return
        dx = event.x-self.drag_last[0]
        dy = event.y-self.drag_last[1]
        if self.drag_origin is not None and (abs(event.x-self.drag_origin[0])+abs(event.y-self.drag_origin[1]) > 4):
            self.dragging = True
        if self.dragging:
            self.surface_azim = ((self.surface_azim + dx*.45 + 180)%360)-180
            self.surface_elev = min(78, max(12, self.surface_elev + dy*.3))
            self.render_surface()
        self.drag_last = (event.x, event.y)

    def _surface_mouse_up(self, event):
        if self.view3d and not self.dragging and self.surface is not None:
            found = self.surface.nearest_vertex(event.x,event.y,max_dist=19)
            if found is not None:
                self.pick(*found)
        self.drag_origin = self.drag_last = None
        self.dragging = False

    def _surface_wheel(self, event):
        self._surface_zoom(1 if event.delta>0 else -1)

    def _surface_zoom(self, direction):
        if not self.view3d:
            return
        self.surface_zoom = min(1.8, max(.55, self.surface_zoom*(1.1 if direction>0 else 1/1.1)))
        self.render_surface()

    def _fit_grid(self, event=None):
        """Fixed-size body cells, with independent frozen scale panes."""
        if self.view3d or self.values is None or not self.cells:
            return
        integrated = (self.display_mode == 'combined')
        self.table_label_width = 92
        self.table_header_height = 40
        if integrated:
            # Three full-sized rows (VE, ignition, AFR) per cell.
            self.table_cell_width = 144
            self.table_cell_height = 100
        else:
            # Restore the pre-v0.8.4 compact single-table presentation.
            # Prefer fitting all 16 columns/rows, while allowing overflow on
            # small displays and respecting the minimum legible label size.
            viewport_w = max(1, self.canvas.winfo_width())
            viewport_h = max(1, self.canvas.winfo_height())
            self.table_cell_width = max(42, (viewport_w - 4) // len(self.x))
            self.table_cell_height = max(23, min(37, (viewport_h - 4) // len(self.y)))
        self.table_content_width = len(self.x)*self.table_cell_width
        self.table_content_height = len(self.y)*self.table_cell_height
        for child in self.gridframe.winfo_children():
            info = child.grid_info()
            if not info: continue
            # The body contains only data cells. 0th row/col are unused.
            child.configure(width=1, height=3 if integrated else 1)
            child.configure(font=(('Consolas',14,'normal') if integrated
                                   else ('Segoe UI',10,'normal')))
        self.gridframe.grid_columnconfigure(0, minsize=0)
        self.gridframe.grid_rowconfigure(0, minsize=0)
        for c in range(1, len(self.x)+1):
            self.gridframe.grid_columnconfigure(c, minsize=self.table_cell_width)
        for r in range(1, len(self.y)+1):
            self.gridframe.grid_rowconfigure(r, minsize=self.table_cell_height)
        for c in range(len(self.x)):
            self.rpm_frame.grid_columnconfigure(c, minsize=self.table_cell_width)
        # Crucial: the left labels must fill the 92px frozen column.
        # v0.8.5 gave the Canvas 92px, but not its internal grid column;
        # Tk therefore squeezed each label into ~one digit at the far left.
        self.load_frame.grid_columnconfigure(0, minsize=self.table_label_width, weight=1)
        for r in range(len(self.y)):
            self.load_frame.grid_rowconfigure(r, minsize=self.table_cell_height)
        for label in self.rpm_frame.winfo_children():
            label.configure(width=1,height=1,font=('Segoe UI',12,'bold'))
        for label in self.load_frame.winfo_children():
            label.configure(width=1,height=1,anchor='center',font=('Segoe UI',11,'bold'))
        self.rpm_canvas.configure(height=self.table_header_height,
                                   scrollregion=(0,0,self.table_content_width,self.table_header_height))
        self.load_canvas.configure(width=self.table_label_width,
                                    scrollregion=(0,0,self.table_label_width,self.table_content_height))
        self.canvas.itemconfigure(self.grid_window, width=self.table_content_width,
                                  height=self.table_content_height)
        self.rpm_canvas.itemconfigure(self.rpm_window, width=self.table_content_width,
                                      height=self.table_header_height)
        self.load_canvas.itemconfigure(self.load_window, width=self.table_label_width,
                                       height=self.table_content_height)
        self.canvas.configure(scrollregion=(0,0,self.table_content_width,self.table_content_height))
        self._sync_axis_scroll()

    def _sync_axis_scroll(self):
        """Synchronize frozen axes after every body scroll (never offset the labels vertically/horizontally)."""
        if self.view3d: return
        self.rpm_canvas.xview_moveto(self.canvas.xview()[0])
        self.load_canvas.yview_moveto(self.canvas.yview()[0])

    @staticmethod
    def _visible_axis_origin(cell_start, cell_size, view_origin, viewport, total,
                             margin_cells=2, center=False):
        """Return a scroll origin containing the selected cell and nearby context.

        center=True is used by Space. Arrow navigation only pans when the
        selected cell crosses a two-cell inner margin. Result is clamped so
        no empty area can appear beyond the map boundary.
        """
        maximum = max(0.0, total - viewport)
        if maximum == 0:
            return 0.0
        if center:
            target = cell_start + cell_size/2 - viewport/2
        else:
            # Keep space for adjacent map cells, but don't require an impossible
            # margin if the viewport is smaller than a few cells.
            margin = min(margin_cells*cell_size, max(0, (viewport-cell_size)*0.35))
            left_boundary = view_origin + margin
            right_boundary = view_origin + viewport - margin
            if cell_start < left_boundary:
                target = cell_start-margin
            elif cell_start+cell_size > right_boundary:
                target = cell_start+cell_size+margin-viewport
            else:
                target = view_origin
        return min(max(0.0,target),maximum)

    def _ensure_selected_visible(self, center=False):
        if self.view3d or not self.values or not self.x or not self.y:
            return
        cw = self.canvas.winfo_width()
        ch = self.canvas.winfo_height()
        if cw < 5 or ch < 5:
            return
        row,col = self.sel
        y_row = display_grid_row(row,len(self.y)) - 1
        cell_x = col*self.table_cell_width
        cell_y = y_row*self.table_cell_height
        origin_x=self.canvas.xview()[0]*self.table_content_width
        origin_y=self.canvas.yview()[0]*self.table_content_height
        target_x=self._visible_axis_origin(cell_x,self.table_cell_width,origin_x,cw,
                                            self.table_content_width,center=center)
        target_y=self._visible_axis_origin(cell_y,self.table_cell_height,origin_y,ch,
                                            self.table_content_height,center=center)
        if self.table_content_width>cw:
            self.canvas.xview_moveto(target_x/self.table_content_width)
        else:
            self.canvas.xview_moveto(0)
        if self.table_content_height>ch:
            self.canvas.yview_moveto(target_y/self.table_content_height)
        else:
            self.canvas.yview_moveto(0)
        self.table_scroll_saved=(self.canvas.xview()[0],self.canvas.yview()[0])
        self._sync_axis_scroll()

    def _event_over_table(self, event):
        # bind_all receives wheel events over comboboxes/buttons too; leave
        # those controls alone. Grid labels are children of gridframe, not canvas.
        widget = event.widget
        while widget is not None:
            if widget in (self.gridframe, self.canvas, self.rpm_frame,
                          self.rpm_canvas, self.load_frame, self.load_canvas):
                return True
            widget = getattr(widget, 'master', None)
        return False

    def _table_mousewheel(self, event):
        if self.view3d or self.values is None or not self._event_over_table(event):
            return
        # Windows: wheel scrolls vertically; Shift+wheel horizontally.
        direction = -1 if event.delta>0 else 1
        horizontal=bool(event.state & 0x0001)
        self._scroll_table_pixels(dx=direction*self.table_cell_width if horizontal else 0,
                                  dy=direction*self.table_cell_height if not horizontal else 0)
        return 'break'

    def _table_linux_wheel(self, event):
        if self.view3d or self.values is None or not self._event_over_table(event):
            return
        direction=-1 if event.num==4 else 1
        horizontal=bool(event.state & 0x0001)
        self._scroll_table_pixels(dx=direction*self.table_cell_width if horizontal else 0,
                                  dy=direction*self.table_cell_height if not horizontal else 0)
        return 'break'

    def _scroll_table_pixels(self, dx=0, dy=0):
        x_origin=self.canvas.xview()[0]*self.table_content_width + dx
        y_origin=self.canvas.yview()[0]*self.table_content_height + dy
        max_x=max(0,self.table_content_width-self.canvas.winfo_width())
        max_y=max(0,self.table_content_height-self.canvas.winfo_height())
        self.canvas.xview_moveto(min(max(x_origin,0),max_x)/self.table_content_width)
        self.canvas.yview_moveto(min(max(y_origin,0),max_y)/self.table_content_height)
        self.table_scroll_saved=(self.canvas.xview()[0],self.canvas.yview()[0])
        self._sync_axis_scroll()

    def refresh_ports(self):
        """Auto-detect exactly one rusEFI ECU, then load its VE table."""
        if self.ecu or self.scanning or self.connection_in_progress:
            return
        self.scanning = True
        self.state.set('rusEFIを自動検索しています…')
        def worker():
            try:
                results=scan_ports()
                self.root.after(0,lambda results=results:self._scan_done(results,None))
            except Exception as exc:
                self.root.after(0,lambda msg=str(exc):self._scan_done([],msg))
        threading.Thread(target=worker,daemon=True).start()

    def _retry_scan(self):
        self.auto_retry_id = None
        if not self.ecu and not self.dirty and not self.scanning:
            self.refresh_ports()

    def _scan_done(self, results, error):
        self.scanning=False
        self.scan_results=results
        if error:
            self.state.set(f'検索失敗: {error}（自動再試行します）')
        else:
            matches=[r for r in results if r.found]
            if len(matches)==1:
                self.port.set(matches[0].port)
                self.state.set(f'検出: {matches[0].port}。VEを読み込んでいます…')
                self.connect()
                return
            if len(matches)>1:
                self.state.set('rusEFIが複数検出されたため自動接続を停止しました（誤接続防止）')
                return
            self.state.set('ECU未検出。USB・ECU電源を確認してください（自動再検索）')
        if self.auto_retry_id is None and not self.dirty:
            self.auto_retry_id=self.root.after(3500,self._retry_scan)

    def _definition_path(self, signature):
        """Find only an exactly matching INI; never guess field positions."""
        root = data_directory()
        path, source = find_ini(signature, root=root)
        self.storage_root = root
        self.ini_source = source
        return path

    def _check_compatible_layout(self, definition, ini_path):
        """Do not enter editing mode on an unknown primary table layout."""
        for label, field, off, fmt, width in (
                ('VE', definition.ve, 8840, 'H', 2),
                ('点火', definition.ignition, 8264, 'h', 2),
                ('目標AFR', definition.afr, 9416, 'B', 1)):
            if not (field.page == 0 and field.offset == off and field.fmt == fmt
                    and field.count == 256 and field.width == width
                    and abs(field.multiplier-0.1) < 1e-9 and field.adder == 0):
                raise ProtocolError(f'未検証の{label}テーブル配置です。書き込みは禁止します。')
        import re
        text = ini_path.read_text(encoding='utf-8-sig', errors='replace')
        for name, off in (('fuelAlgorithm',456),('veOverrideMode',1609),
                          ('ignOverrideMode',1636),('afrOverrideMode',1611)):
            pattern=rf'^\s*{name}\s*=\s*bits,\s*U08,\s*{off}\s*,'
            if not re.search(pattern,text,re.M):
                raise ProtocolError(f'未検証の設定フィールド {name} です。')

    def connect(self):
        if self.ecu or self.connection_in_progress:
            return
        self.connection_in_progress = True
        port=self.port.get().strip().upper()
        if not port:
            self.connection_in_progress = False
            self.state.set('COMポートを特定できませんでした')
            return
        candidate=None
        try:
            import re
            if not re.fullmatch(r'COM[1-9][0-9]*', port):
                raise ProtocolError('ポート名はCOM3のように入力してください。')
            candidate=ECU(port)
            try:
                signature=candidate.signature()
            except ProtocolError as exc:
                match = next((r for r in self.scan_results if r.port == port and r.found), None)
                if match:
                    raise ProtocolError(
                        f'{port} はスキャン時にrusEFIとして確認済みです。\n'
                        f'署名: {match.signature}\n'
                        f'ただし本接続のCRC通信が失敗しました: {exc}\n'
                        'COMポートの誤選択とは限らず、通信プロトコルの実装を調査する必要があります。'
                    ) from exc
                raise
            if 'uaefi_pro' not in signature.lower():
                raise ProtocolError(f'uaEFI PRO F7以外の署名は未検証です: {signature}')
            ini=self._definition_path(signature)
            definition=Definition(ini)
            self._check_compatible_layout(definition, ini)
            if definition.signature!=signature:
                raise ProtocolError(f'INI署名の不一致\nECU: {signature}\nINI: {definition.signature}')
            x=definition.rpm_bins.decode(candidate.read_field(definition.rpm_bins))
            y=definition.load_bins.decode(candidate.read_field(definition.load_bins))
            dynamic_axis = bool(definition.load_bins.unresolved_display_scale)
            algorithm, override = candidate.read_ve_load_mode()
            # 0=default: fuelAlgorithm 0 is Speed Density (MAP).
            # 1=explicit MAP, 2=TPS. In other modes MAP position is invalid.
            uses_map = (override == 1 or (override == 0 and algorithm == 0))
            dynamic_axis = dynamic_axis and not uses_map
            ve=definition.ve.decode(candidate.read_field(definition.ve))
            ix=definition.ignition_rpm_bins.decode(candidate.read_field(definition.ignition_rpm_bins))
            iy=definition.ignition_load_bins.decode(candidate.read_field(definition.ignition_load_bins))
            ignition=definition.ignition.decode(candidate.read_field(definition.ignition))
            ax=definition.afr_rpm_bins.decode(candidate.read_field(definition.afr_rpm_bins))
            ay=definition.afr_load_bins.decode(candidate.read_field(definition.afr_load_bins))
            afr=definition.afr.decode(candidate.read_field(definition.afr))
            afr_algorithm, afr_override=candidate.read_afr_load_mode()
            afr_map_mode=(afr_override == 1 or (afr_override == 0 and afr_algorithm == 0))
            afr_dynamic=bool(definition.afr_load_bins.unresolved_display_scale) and not afr_map_mode
            if len(ax)!=16 or len(ay)!=16 or len(afr)!=256:
                raise ProtocolError('目標AFRマップ16×16の読取長が不正')
            if not all(math.isfinite(v) for v in ax+ay+afr):
                raise ProtocolError('目標AFRに非数値があります')
            if not all(a<b for a,b in zip(ax,ax[1:])) or not all(a<b for a,b in zip(ay,ay[1:])):
                raise ProtocolError('目標AFRマップの軸が昇順ではありません')
            if not all(0 <=v<=25.5 for v in afr):
                raise ProtocolError('目標AFRに不正値があります')
            ign_algorithm, ign_override=candidate.read_ignition_load_mode()
            ignition_map_mode=(ign_override == 1 or (ign_override == 0 and ign_algorithm == 0))
            ign_dynamic=bool(definition.ignition_load_bins.unresolved_display_scale) and not ignition_map_mode
            if len(ix)!=16 or len(iy)!=16 or len(ignition)!=256:
                raise ProtocolError('点火マップ16x16の読取長が不正')
            if not all(math.isfinite(v) for v in ix+iy+ignition):
                raise ProtocolError('点火マップに非数値があります')
            if not all(a<b for a,b in zip(ix,ix[1:])) or not all(a<b for a,b in zip(iy,iy[1:])):
                raise ProtocolError('点火マップの軸が昇順ではありません')
            if not all(-20<=v<=90 for v in ignition):
                raise ProtocolError('点火時期の値が想定範囲外です')
            if len(x)!=16 or len(y)!=16 or len(ve)!=256:
                raise ProtocolError(f'16×16以外のテーブルは未対応 ({len(x)}×{len(y)} / {len(ve)})')
            if not all(math.isfinite(v) for v in x+y+ve):
                raise ProtocolError('ECUから読み取ったテーブルに不正な数値があります')
            if not all(a<b for a,b in zip(x,x[1:])) or not all(a<b for a,b in zip(y,y[1:])):
                raise ProtocolError('RPMまたは負荷軸の値が昇順ではありません')
            if not (0<=x[0]<x[-1]<=20000 and 0<=y[0]<y[-1]<=300):
                raise ProtocolError('RPM/負荷軸が想定範囲外です')
            if not all(0<=v<=300 for v in ve):
                raise ProtocolError('VE値が想定範囲外です')
            rpm,mp=candidate.live(definition.rpm,definition.map)
            if not (0<=rpm<=20000 and -20<=mp<=300):
                raise ProtocolError(f'RPM/MAP読取値が不正: {rpm}, {mp}')
            # Snapshot the entire primary calibration page BEFORE allowing
            # any edits. This is the pre-edit state used at Burn time.
            # A raw page read uses only existing 'R' commands and is read-only.
            # Only the known primary calibration page layout is supported.
            # An otherwise matching INI with changed page size must not be used.
            from ecu_link import _linevalue
            page_size = _linevalue(ini.read_text(encoding='utf-8-sig', errors='replace'), 'pageSize')
            if not page_size or int(page_size.split(',')[0].strip()) != 17732:
                raise ProtocolError('未検証の設定ページサイズです。バックアップと書き込みを停止しました。')
            original = candidate.read_field(Field(0, 0, 'B', 17732))
            for checked in (definition.ve, definition.ignition, definition.afr,
                            definition.rpm_bins, definition.load_bins):
                actual = candidate.read_field(checked)
                if original[checked.offset:checked.offset + checked.size] != actual:
                    raise ProtocolError('バックアップ用設定イメージとマップが不一致。書き込みを許可しません。')
            self.baseline_page0 = original
            self.snapshot_ini = ini
            self.snapshot_signature = signature
            self.ecu=candidate; candidate=None
            self.definition=definition
            self.tables = {
                'fuel': {'field':definition.ve,'x':x,'y':y,'values':[ve[r*16:(r+1)*16] for r in range(16)],'unverified':dynamic_axis},
                'ignition': {'field':definition.ignition,'x':ix,'y':iy,'values':[ignition[r*16:(r+1)*16] for r in range(16)],'unverified':ign_dynamic},
                'afr': {'field':definition.afr,'x':ax,'y':ay,'values':[afr[r*16:(r+1)*16] for r in range(16)],'unverified':afr_dynamic}
            }
            self.ignition_mode_ok=ignition_map_mode
            self.afr_mode_ok=afr_map_mode
            if self.display_mode == 'combined' and not self._combined_axes_compatible():
                self.display_mode = self.mode
                self._paint_mode_buttons()
                messagebox.showwarning('統合表示を解除しました',
                    'ECUの3マップの座標軸または負荷方式が一致しないため、統合表示は使用できません。')
            self._activate_table()
            self.sel=(0,0);self.history=[];self.dirty=False;self.locked=False
            self.burn_button.configure(state='disabled')
            self.state.set(f'接続中 {port} | {signature} | INI: {self.ini_source} | 変更前の設定取得済み')
            self._display_live_values({'rpm': rpm, 'map': mp})
            self.draw();self.update_live_point()
            if dynamic_axis:
                messagebox.showwarning('負荷軸は表示換算未確定',
                    'INIのveLoadBinsの倍率はECU設定によって変わる条件式です。\n'
                    '軸はECU内の生値で表示し、MAP追従・Spaceジャンプを無効にしました。\n'
                    'VEマップの読み取りと表示は可能です。書き込み・Burnは禁止したままです。')
            self.poll_id=self.root.after(300,self.poll)
        except Exception as exc:
            self.locked=True
            self.burn_button.configure(state='disabled')
            self.state.set(f'ECU読み込み失敗: {exc}')
            # Do not loop indefinitely on a detected but incompatible ECU.
        finally:
            if candidate:candidate.close()
            self.connection_in_progress = False

    def _activate_table(self):
        tab=self.tables[self.mode]
        self.x=tab['x']; self.y=tab['y']; self.values=tab['values']
        self.load_axis_unverified=tab['unverified']
        self.interp_cells=set();self.interp_weights={};self.live_point=None

    def _record_step(self, event=None):
        # Store the user's VE/ignition increment separately from fixed AFR.
        if self.mode != 'afr':
            self.last_non_afr_step = self.step.get()

    def _sync_step_control(self):
        # A target AFR byte represents 0.1 gasoline-equivalent AFR exactly.
        # The combobox should truthfully show the effective increment, without
        # losing the setting the user selected for VE/ignition maps.
        if self.mode == 'afr':
            if not self.afr_step_fixed:
                self.last_non_afr_step = self.step.get()
            self.step.set('0.1')
            self.step_combo.configure(state='disabled')
            self.afr_step_fixed = True
        else:
            if self.afr_step_fixed:
                self.step.set(self.last_non_afr_step)
            self.step_combo.configure(state='readonly')
            self.afr_step_fixed = False

    def _paint_mode_buttons(self):
        for key, b in self.mode_buttons.items():
            active=key==self.display_mode
            b.configure(bg=('#2363ad' if active else '#ececec'),
                        fg=('white' if active else '#222222'),
                        activebackground=('#2363ad' if active else '#d6e7fa'),
                        relief=('sunken' if active else 'raised'))

    def _combined_axes_compatible(self):
        """A row/column must refer to the same physical RPM/load on all maps.

        No implied resampling and no cross-table write at a mismatched index.
        """
        if not self.tables:
            return True
        maps = [self.tables[k] for k in ('fuel', 'ignition', 'afr')]
        if any(t['unverified'] for t in maps):
            return False
        if not (self.ignition_mode_ok and self.afr_mode_ok):
            return False
        base = maps[0]
        return all(
            len(tab['x']) == len(base['x']) == 16
            and len(tab['y']) == len(base['y']) == 16
            and all(abs(a-b) < .001 for a,b in zip(tab['x'],base['x']))
            and all(abs(a-b) < .001 for a,b in zip(tab['y'],base['y']))
            for tab in maps[1:]
        )

    def switch_mode(self, target):
        if target not in ('fuel','ignition','afr','combined'):
            return
        if target == 'combined' and not self._combined_axes_compatible():
            messagebox.showwarning('統合表示を利用できません',
                '燃料・点火・目標AFRの回転数軸／負荷軸、または負荷方式が一致しません。\n'
                '異なる座標の数値を同じセルとして扱わないため、統合表示を禁止します。')
            return
        if self.editor: self.cancel_edit()
        if target == self.display_mode:
            return
        self.display_mode=target
        if target != 'combined':
            self.mode=target
            self.edit_target.set(target)
        self._sync_step_control()
        self._paint_mode_buttons()
        if self.tables:
            self._activate_table()
            # Keep selection when changing maps: same operating point stays visible.
            self.draw()
            self.update_live_point()
        if target == 'combined':
            self.state.set('統合マップ：ラジオボタン／Alt+V・I・Aで編集対象を選択。セル内のクリック切替は不要です。')
        elif target == 'afr':
            self.state.set('目標AFR：値を上げると薄く、下げると濃くなります（ガソリン換算値）。')
        self.root.focus_set()

    def _on_target_radio(self):
        self.set_edit_target(self.edit_target.get())

    def hotkey_target(self, event, target):
        self.set_edit_target(target)
        return 'break'

    def set_edit_target(self, target):
        if target not in ('fuel','ignition','afr'):
            return
        if self.editor:
            self.cancel_edit()
        if self.display_mode != 'combined':
            # Standalone view: these shortcuts also switch the visible map.
            self.switch_mode(target)
            self.edit_target.set(target)
            return
        if self.mode == target:
            self.edit_target.set(target)
            return
        self.mode = target
        self.edit_target.set(target)
        self._sync_step_control()
        if self.tables:
            self._activate_table()
            self.update_live_point()
            self.paint()
        self.root.focus_set()

    def current_field(self):
        return self.tables[self.mode]['field']

    def _display_live_values(self, values):
        """Render ECU-reported values (not interpolated map values)."""
        self.live_sample_ready = True
        self.live_rpm = values['rpm']
        self.live_map = values['map']
        self.rpm_text.set(f'{self.live_rpm:.0f}')
        self.map_text.set(f'{self.live_map:.1f}')
        for key, variable, low, high in (
                ('timing', self.timing_text, -180, 180),
                ('tps', self.tps_text, -5, 105),
                ('measured_afr', self.measured_afr_text, 0.1, 100),
                ('coolant', self.coolant_text, -50, 170),
                ('intake', self.intake_text, -50, 170)):
            value = values.get(key)
            if value is None or (key == 'measured_afr' and value == 0):
                variable.set('—')  # Channel absent from the verified INI.
                valid = False
            elif not math.isfinite(value) or not low <= value <= high:
                variable.set('異常')  # Suspect sensor; do not invent a value.
                valid = False
            else:
                variable.set(f'{value:.1f}')
                valid = True
            if key == 'measured_afr':
                self.live_value_labels[key].configure(foreground=LIVE_ALERT_FG if variable.get() == '異常' else LIVE_NORMAL_FG)
            if key in ('coolant', 'intake'):
                threshold = COOLANT_ALERT_C if key == 'coolant' else INTAKE_ALERT_C
                # Invalid sensors are also highlighted; absent sensors stay neutral.
                alert = (variable.get() == '異常' or (valid and value >= threshold))
                self.live_value_labels[key].configure(
                    foreground=LIVE_ALERT_FG if alert else LIVE_NORMAL_FG)

    def _capture_live_snapshot(self):
        """Copy the displayed poll sample, without another ECU request or write."""
        if not self.live_sample_ready:
            return
        for key, variable in self.live_variables.items():
            alert = str(self.live_value_labels[key].cget('foreground')) == LIVE_ALERT_FG
            self.snapshot_value_labels[key].configure(
                text=variable.get(), foreground=LIVE_ALERT_FG if alert or variable.get() == '異常' else SNAPSHOT_FG)

    def _clear_live_snapshot(self):
        self.live_sample_ready = False
        for label in self.snapshot_value_labels.values():
            label.configure(text='—', foreground=SNAPSHOT_FG)

    def disconnect(self):
        if self.poll_id is not None:
            self.root.after_cancel(self.poll_id);self.poll_id=None
        if self.ecu: self.ecu.close()
        self.ecu=self.definition=None
        self._clear_live_snapshot()
        self.live_point = self.live_rpm = self.live_map = None
        self.locked=True
        self.burn_button.configure(state='disabled')
        for value in (self.rpm_text, self.map_text, self.timing_text,
                      self.coolant_text, self.tps_text, self.intake_text, self.measured_afr_text):
            value.set('—')
        for key in ('coolant', 'intake', 'measured_afr'):
            self.live_value_labels[key].configure(foreground=LIVE_NORMAL_FG)
        self.state.set('ECU切断。電源断の場合はRAM変更が失われている可能性があります。')
        # Do not silently discard history/dirty; we cannot assume RAM persisted.
        return True

    def poll(self):
        self.poll_id=None
        if not self.ecu:return
        try:
            values=self.ecu.live_channels(self.definition.live_fields)
            rpm,mp=values['rpm'],values['map']
            if not (math.isfinite(rpm) and math.isfinite(mp) and 0<=rpm<=20000 and -20<=mp<=300):
                raise ProtocolError('RPM/MAPが不正な値です')
            self._display_live_values(values)
            self.update_live_point()
            self.poll_id=self.root.after(300,self.poll)
        except Exception as exc:
            had_unsaved=self.dirty
            self.disconnect()
            self.state.set(f'通信切断: {exc}。' + ('未Burnの変更は保存できていません。' if had_unsaved else '電源確認後に再接続します。'))
            if not had_unsaved and self.auto_retry_id is None:
                self.auto_retry_id=self.root.after(1500,self._retry_scan)

    def _bounding_pair(self, axis, value):
        if len(axis) < 2:
            return (0, 0)
        if value <= axis[0]:
            return (0, 1)
        if value >= axis[-1]:
            return (len(axis)-2, len(axis)-1)
        for i in range(len(axis)-1):
            if axis[i] <= value <= axis[i+1]:
                return (i, i+1)
        return (len(axis)-2, len(axis)-1)

    @staticmethod
    def _interp_weights(x_axis, y_axis, rpm, load):
        """Bilinear VE table weights, clamped at axis endpoints.

        This visualizes the 4 cell contributions implied by RPM and MAP
        axes. It does not modify the ECU's actual interpolation algorithm.
        """
        def pair(axis, value):
            if len(axis)<2:
                raise ValueError('補間には2点以上の軸が必要です')
            if value<=axis[0]:
                return 0, 1, 0.0
            if value>=axis[-1]:
                return len(axis)-2,len(axis)-1,1.0
            for i in range(len(axis)-1):
                if axis[i]<=value<=axis[i+1]:
                    fraction=(value-axis[i])/(axis[i+1]-axis[i])
                    return i,i+1,fraction
            raise ValueError('負荷軸または回転数軸の値が不正です')
        c0,c1,tx=pair(x_axis,rpm)
        r0,r1,ty=pair(y_axis,load)
        return {
            (r0,c0):(1-tx)*(1-ty),
            (r0,c1):tx*(1-ty),
            (r1,c0):(1-tx)*ty,
            (r1,c1):tx*ty,
        }

    @staticmethod
    def _weight_color(weight):
        """Pale to saturated blue; enough contrast for VE numbers."""
        t=max(0.0,min(1.0,weight))
        pale=(245,249,255)
        deep=(73,141,225)
        return '#'+''.join(f'{round(a+(b-a)*t):02x}' for a,b in zip(pale,deep))

    def update_live_point(self):
        if (self.load_axis_unverified or
                (self.mode=='ignition' and not self.ignition_mode_ok) or
                (self.mode=='afr' and not self.afr_mode_ok)):
            self.live_point=None
            self.interp_cells=set()
            self.interp_weights={}
            return
        if self.values is None or self.live_rpm is None:return
        c=min(range(len(self.x)),key=lambda i:abs(self.x[i]-self.live_rpm))
        r=min(range(len(self.y)),key=lambda i:abs(self.y[i]-self.live_map))
        weights=self._interp_weights(self.x,self.y,self.live_rpm,self.live_map)
        # Round only for change detection; retain unrounded values for display.
        changed=(self.live_point!=(r,c) or
                 self.interp_cells!=set(weights) or
                 any(abs(self.interp_weights.get(k,-1)-v)>0.005 for k,v in weights.items()))
        if changed:
            self.live_point=(r,c)
            self.interp_cells=set(weights)
            self.interp_weights=weights
            self.paint()

    def _cell_text(self, r, c):
        if self.display_mode != 'combined':
            return f'{self.values[r][c]:g}'
        labels = (('fuel','V'),('ignition','I'),('afr','A'))
        return '\n'.join(
            f'{">" if self.mode == name else " "}{tag} {self.tables[name]["values"][r][c]:.1f}'
            for name,tag in labels
        )

    def draw(self):
        for frame in (self.gridframe, self.rpm_frame, self.load_frame):
            for child in frame.winfo_children(): child.destroy()
        self.cells=[]
        if self.values is None:
            return
        self.corner_label.configure(text=('負荷 / rpm' if self.load_axis_unverified else 'kPa / rpm'))
        for c,v in enumerate(self.x):
            tk.Label(self.rpm_frame,text=f'{v:g}',relief='ridge',bg='#dbe4ef').grid(row=0,column=c,sticky='nsew')
        for r,row in enumerate(self.values):
            visual_row = display_grid_row(r, len(self.values))
            tk.Label(self.load_frame,text=f'{self.y[r]:g}',relief='ridge',bg='#dbe4ef').grid(row=visual_row-1,column=0,sticky='nsew')
            widgets=[]
            for c,v in enumerate(row):
                w=tk.Label(self.gridframe, text=self._cell_text(r,c),
                           relief='solid', borderwidth=1, padx=1, pady=0,
                           justify='left' if self.display_mode == 'combined' else 'center',
                           cursor='hand2')
                w.grid(row=visual_row,column=c+1,sticky='nsew')
                w.bind('<Button-1>',lambda e,r=r,c=c:self.pick(r,c))
                w.bind('<Double-Button-1>',lambda e,r=r,c=c:self.double_edit(r,c))
                widgets.append(w)
            self.cells.append(widgets)
        self._sync_view()
        self.paint()
        self.root.after_idle(self._on_canvas_configure)
        self.root.after_idle(self._ensure_selected_visible)

    def paint(self):
        if self.values is None:return
        for r,row in enumerate(self.cells):
            for c,w in enumerate(row):
                is_sel = (r,c)==self.sel
                weight=self.interp_weights.get((r,c))
                is_interp=weight is not None
                # The selected cell is marked with an orange border rather
                # than a solid fill, so its interpolation shade stays visible.
                bg=self._weight_color(weight) if is_interp else 'white'
                outline='#db7b16' if is_sel else '#2d6cdf'
                w.configure(
                    text=self._cell_text(r,c),
                    bg=bg,
                    font=(('Consolas',14,'bold' if is_sel else 'normal')
                          if self.display_mode == 'combined'
                          else ('Segoe UI',10,'bold' if is_sel else 'normal')),
                    highlightthickness=(2 if is_interp or is_sel else 0),
                    highlightbackground=outline,
                    highlightcolor=outline
                )
        r,c=self.sel
        interp_note = '' if self.load_axis_unverified else (' | 黄：現在位置・青丸：補間4セル' if self.view3d else ' | 青の濃さ＝4点補間の寄与率')
        selected_weight=self.interp_weights.get((r,c))
        if selected_weight is not None:
            interp_note += f' | このセル {selected_weight*100:.0f}%'
        selected_details = (
            f'VE {self.tables["fuel"]["values"][r][c]:g} / '
            f'点火 {self.tables["ignition"]["values"][r][c]:g}° / '
            f'AFR {self.tables["afr"]["values"][r][c]:g} / 編集: {self._mode_label()}'
            if self.display_mode == 'combined' and self.tables else
            f'{self._mode_label()} {self.values[r][c]:g}'
        )
        self.status.set(f'選択: {self.x[c]:g} rpm × {self.y[r]:g} {'負荷生値' if self.load_axis_unverified else 'kPa'} | {selected_details} | 変更 {len(self.history)} 件'+(' | 未Burn' if self.dirty else '') + interp_note)
        if self.view3d:
            self.render_surface()

    def pick(self,r,c,center=False):
        if self.editor:self.cancel_edit()
        self.sel=(r,c)
        self.paint()
        self._ensure_selected_visible(center=center)
        self.root.focus_set()

    def double_edit(self,r,c):
        self.pick(r,c);self.edit()

    def jump(self):
        if self.load_axis_unverified or self.values is None or self.live_point is None or self.editor:return
        self._capture_live_snapshot()
        self.pick(*self.live_point,center=True)

    def jump_event(self,event=None):
        if self.editor:return 'break'
        self.jump();return 'break'

    def key_adjust(self,event,sign):
        if event.state & 0x000C or isinstance(event.widget,(tk.Entry,ttk.Entry,ttk.Combobox)):return
        self.adjust(sign);return 'break'

    def navigate(self,dr,dc):
        if self.values is None or self.editor:
            return
        r,c=self.sel
        self.pick(min(len(self.y)-1,max(0,r-dr)),min(len(self.x)-1,max(0,c+dc)))
        return 'break'

    def number_start(self,event):
        if self.editor or self.values is None or (event.state & 0x000C):return
        if isinstance(event.widget,(tk.Entry,ttk.Entry,ttk.Combobox)):return
        if event.char in '0123456789.-':
            self.edit(initial=event.char);return 'break'

    def edit(self,event=None,initial=None):
        if self.values is None or self.editor:return 'break'
        r,c=self.sel
        if self.view3d:
            entry=ttk.Entry(self.canvas,width=12,justify='center')
            self.editor_window=self.canvas.create_window(
                max(110,self.canvas.winfo_width()//2), 32,
                window=entry, tags='surface-editor')
        else:
            entry=ttk.Entry(self.gridframe,width=8,justify='center')
            entry.grid(row=display_grid_row(r,len(self.values)),column=c+1,sticky='nsew')
        entry.insert(0,f'{self.values[r][c]:g}' if initial is None else initial)
        if initial is None:entry.selection_range(0,'end')
        self.editor=entry;entry.focus_set()
        entry.bind('<Return>',self.confirm_edit)
        entry.bind('<KP_Enter>',self.confirm_edit)
        entry.bind('<Escape>',self.cancel_edit)
        entry.bind('<FocusOut>',self.cancel_edit)
        return 'break'

    def cancel_edit(self,event=None):
        editor=self.editor;self.editor=None
        if editor:editor.destroy()
        if self.editor_window is not None:
            self.canvas.delete(self.editor_window)
            self.editor_window=None
        self.root.focus_set();return 'break'

    def _mode_label(self):
        return {'fuel':'VE', 'ignition':'点火時期', 'afr':'目標AFR'}[self.mode]

    def _value_limits(self):
        # Conservative gasoline-equivalent AFR setting range; the raw table
        # can represent 0.0..25.5, but fuel targets should not use extremes.
        return {'fuel':(0,300), 'ignition':(-20,90), 'afr':(8.8,22.0)}[self.mode]

    def confirm_edit(self,event=None):
        if not self.editor:return 'break'
        try:val=float(self.editor.get().strip())
        except ValueError:
            messagebox.showwarning('数値入力','数値を入力してください');return 'break'
        lo,hi=self._value_limits()
        if not math.isfinite(val) or not lo<=val<=hi:
            messagebox.showwarning('範囲外', f'{self._mode_label()}の許容範囲は {lo:g}〜{hi:g} です');return 'break'
        self.cancel_edit()
        self.change(round(val,1));return 'break'

    def adjust(self,sign):
        if self.values is None or self.editor:return
        r,c=self.sel
        if self.mode == 'afr':
            delta = 0.1   # Fixed regardless of the VE/ignition combobox value.
        else:
            try: delta = float(self.step.get())
            except ValueError: return
        self.change(round(self.values[r][c]+sign*delta,1))

    def change(self,val):
        lo,hi=self._value_limits()
        if self.values is None or self.locked or self.load_axis_unverified or not lo<=val<=hi:
            return
        r,c=self.sel
        old=self.values[r][c]
        if abs(old-val)<0.00001:
            return
        if not self.ecu or not self.definition:
            return
        try:
            # Validate one-cell bounds against the *exact* firmware INI.
            field=self.current_field()
            idx=r*len(self.x)+c
            expected_formats = {'fuel':('H',2,8840), 'ignition':('h',2,8264), 'afr':('B',1,9416)}
            fmt, width, offset = expected_formats[self.mode]
            if not (field.page == 0 and field.offset == offset and field.fmt == fmt
                    and field.count == 256 and field.width == width
                    and abs(field.multiplier - 0.1) < 1e-9 and field.adder == 0
                    and idx in range(256)):
                raise ProtocolError('未検証のテーブル配置・データ形式なので書込禁止')
            from ecu_link import Field
            one=Field(field.page,field.offset+idx*field.width,field.fmt,1,field.multiplier,field.adder)
            before_raw=self.ecu.read_field(one)
            expected_old=one.encode(old)
            if before_raw!=expected_old:
                raise ProtocolError(f'編集前のECU値が画面値と不一致（ECU={one.decode(before_raw)[0]:g}, 画面={old:g}）')
            new_raw=one.encode(val)
            if len(new_raw)!=width:
                raise ProtocolError('セル書込サイズが不正です')
            # Sends only the two bytes belonging to the selected VE cell.
            # write_one also performs byte-for-byte readback verification.
            self.ecu.write_one(field, idx, val)
            after_raw=self.ecu.read_field(one)
            if after_raw != new_raw:
                raise ProtocolError('VE書込後の二重照合に失敗しました')
        except Exception as exc:
            self.locked=True
            self.burn_button.configure(state='disabled')
            self.state.set('セル書込に失敗・操作停止（RAM状態不明）')
            messagebox.showerror('セル書込失敗・ロック', f'{exc}\nECUの設定をrusEFI tunerで確認してください。')
            return
        actual=one.decode(new_raw)[0]
        self.values[r][c]=round(actual,1)
        self.history.append((self.mode,r,c,old))
        self.dirty=True
        self.burn_button.configure(state='normal')
        self.state.set('ECU RAMの変更を読戻し照合済み（未Burn）')
        self.paint()

    def undo_event(self,event=None):
        if self.editor:
            self.cancel_edit()
            return 'break'
        self.undo()
        return 'break'

    def undo(self):
        if not self.history or self.locked or self.editor:return
        mode,r,c,v=self.history[-1]
        if self.mode != mode:
            if self.display_mode == 'combined':
                self.set_edit_target(mode)  # Undo must not leave integrated view.
            else:
                self.switch_mode(mode)
        self.sel=(r,c)
        count=len(self.history)
        # change() performs the same ECU read-before-write/write-verify safeguards.
        self.change(v)
        if not self.locked and len(self.history)==count+1:
            self.history.pop()  # remove synthetic inverse operation
            self.history.pop()  # remove undone operation
            self.paint()

    def burn(self):
        if not self.ecu or not self.dirty or self.locked:
            return
        # Only engine RPM determines whether the engine is stopped.
        # In particular, MAP must NOT be used here: the intake manifold
        # may remain under vacuum briefly after shutdown.
        try:
            rpm=self.ecu.read_rpm_only(self.definition.rpm)
        except Exception as exc:
            messagebox.showwarning('RPM読取失敗（再試行可能）',
                f'RPMを取得できませんでした: {exc}\n通信を確認して再度Burnしてください。')
            return
        if not math.isfinite(rpm) or rpm != 0:
            messagebox.showinfo('エンジン停止待ち',
                f'現在 {rpm:g} rpmです。0 rpmになってからBurnを再度押してください。\n未保存の変更は保持されています。')
            return
        try:
            # Verify both pages because burning page 0 commits both the
            # VE and the ignition table, even when only one is selected.
            for mode,tab in self.tables.items():
                field=tab['field']
                if field.page!=0:
                    raise ProtocolError('書込対象ページが想定外です')
                actual=field.decode(self.ecu.read_field(field))
                expected=[v for row in tab['values'] for v in row]
                if len(actual)!=len(expected) or any(abs(a-b)>0.051 for a,b in zip(actual,expected)):
                    raise ProtocolError(f'{mode}のRAMと画面の値が一致しません。Burnを中止します。')
            if not messagebox.askyesno('Burn確認',
                'ECU RPM=0を確認しました。\nBurn前に変更前のMSQを自動保存し、\n燃料・点火・目標AFRの変更を不揮発メモリーへ保存しますか？'):
                return
            if (self.baseline_page0 is None or self.snapshot_ini is None or
                    self.snapshot_signature != self.definition.signature or
                    self.storage_root is None):
                raise ProtocolError('接続時バックアップがありません。Burnを中止しました。')
            # Snapshot the edited RAM image as the baseline for the next Burn.
            # The MSQ backup always comes from initial/pre-previous-burn RAM.
            fresh_page0 = self.ecu.read_field(Field(0, 0, 'B', len(self.baseline_page0)))
            backup_path = save_before_burn(
                self.storage_root, self.snapshot_ini,
                self.snapshot_signature, self.baseline_page0)
            self.ecu.burn(0)
            self.baseline_page0 = fresh_page0
            self.dirty=False
            self.history.clear()
            self.burn_button.configure(state='disabled')
            self.state.set(f'Burn応答受信 | 変更前バックアップ: {backup_path}')
            self.paint()
            messagebox.showinfo('Burn', f'Burn成功応答を受信しました。\n変更前バックアップ: {backup_path}\n\nMSQの復元互換性は実機側で別途確認してください。')
        except Exception as exc:
            # A transient/stale RPM must not lock the application.
            # A failed integrity check also does not authorize a Burn.
            # Keep dirty true and allow a retry once the issue is corrected.
            self.burn_button.configure(state='normal' if self.dirty and not self.locked else 'disabled')
            messagebox.showerror('Burnできませんでした（再試行可能）',str(exc))

    def close(self):
        if self.ecu and self.dirty:
            if not messagebox.askyesno('未Burn','ECUのRAMに未Burnの変更があります。終了しますか？'):return
        if self.auto_retry_id:self.root.after_cancel(self.auto_retry_id)
        if self.poll_id:self.root.after_cancel(self.poll_id)
        if self.ecu:self.ecu.close()
        self.root.destroy()


if __name__=='__main__':
    root=tk.Tk()
    App(root)
    root.mainloop()
