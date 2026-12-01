"""Single-document/project lifecycle. Shared callbacks serve menus, keys and buttons."""
from pathlib import Path
import tkinter as tk
from tkinter import ttk
from app.dialogs import Form, choice
from project.model import Project, ASSETS, sha
from project.files import atomic_bytes, filename, directory, protected, transaction, project_lock
from toolchain.controller import Controller

class Management:
    def setup_management(self):
        self.active_dialog = None
        self.dialog_history = []
        self.actions = {
          'new_project':('Novo projeto',self.new_project), 'open_project':('Abrir projeto',self.open_project),
          'save_project':('Salvar projeto',self.save_project), 'save_project_as':('Salvar projeto como',self.save_project_as),
          'rename_project':('Renomear projeto',self.rename_project), 'close_project':('Fechar projeto',self.close_project),
          'new_file':('Novo arquivo',self.new_file), 'open_document':('Abrir arquivo',self.open_document),
          'save':('Salvar',self.save_document), 'saveas':('Salvar como',self.save_as),
          'rename_file':('Renomear arquivo',self.rename_file), 'delete_file':('Excluir arquivo',self.delete_file),
          'close_document':('Fechar documento',self.close_document), 'exit':('Sair',self.close),
          'choose_source':('Selecionar fonte principal',self.choose_source), 'choose_config':('Selecionar configuração',self.choose_config),
          'libraries':('Bibliotecas',self.choose_libraries), 'refresh':('Atualizar árvore',self.refresh_tree),
          'build':('Build',self.build), 'run':('Run',self.run), 'stop':('Stop',self.stop), 'clean':('Clean Build',self.clean)}
        menu = tk.Menu(self.root); self.menu_entries = []
        for title, keys in [('Arquivo',list(self.actions)[:14]),('Projeto',['choose_source','choose_config','libraries','refresh']),('Execução',['build','run','stop','clean'])]:
            submenu = tk.Menu(menu, tearoff=False)
            for key in keys:
                label, callback = self.actions[key]
                submenu.add_command(label=label, command=callback)
                self.menu_entries.append((key,submenu,submenu.index('end')))
            menu.add_cascade(label=title, menu=submenu)
        edit = tk.Menu(menu, tearoff=False)
        for label, event in [('Desfazer','<<Undo>>'),('Refazer','<<Redo>>'),('Recortar','<<Cut>>'),('Copiar','<<Copy>>'),('Colar','<<Paste>>'),('Selecionar tudo','<<SelectAll>>')]:
            edit.add_command(label=label, command=lambda e=event: self.editor.text.event_generate(e))
        menu.add_cascade(label='Editar', menu=edit); self.root.config(menu=menu)
        self.shortcuts = {'<Command-n>':'new_file','<Command-o>':'open_document','<Command-s>':'save','<Command-Shift-S>':'saveas','<Command-Shift-N>':'new_project','<Command-w>':'close_document','<Command-q>':'exit'}
        for sequence,key in self.shortcuts.items():
            self.root.bind(sequence, lambda event,k=key: self.invoke_shortcut(k))
        self.root.createcommand('tk::mac::Quit', self.close)
        self.context = tk.Menu(self.root, tearoff=False)
        for key in ['open_document','rename_file','delete_file','choose_source','refresh']:
            self.context.add_command(label=self.actions[key][0],command=self.actions[key][1])
        self.files.bind('<Button-2>',self.context_menu); self.files.bind('<Control-Button-1>',self.context_menu)
        for key, mapped in [('new','new_project'),('open','open_project'),('save','save'),('saveas','saveas')]:
            self.buttons[key].configure(command=self.actions[mapped][1])
        self.root.protocol('WM_DELETE_WINDOW',self.close)

    def invoke_shortcut(self,key): self.actions[key][1](); return 'break'

    def context_menu(self,event):
        if not self.ready(True): return
        row = self.files.identify_row(event.y)
        if not row or row.startswith('@'): return
        path=self.project.file(row)
        if not path.is_file(): return
        if path!=self.current_file:
            if not self.discard_or_save(): return
            if self.safe(lambda:self.open_file(path)) is not True: return
        self.files.selection_set(row)
        self.context.tk_popup(event.x_root,event.y_root)

    def ready(self, project=False):
        if self.controller and self.controller.busy:
            self.diagnostic('Pare a execução atual antes de alterar arquivos ou projetos.'); return False
        if project and not self.project: return False
        return True

    def form(self,kind,title,fields,callback,accept='Confirmar'):
        return Form(self,kind,title,fields,callback,accept).show()

    def discard_or_save(self):
        if not self.editor.modified: return True
        answer = choice(self,'unsaved','Alterações não salvas','Salvar as alterações antes de continuar?', [('save','Salvar'),('discard','Descartar'),('cancel','Cancelar')])
        return answer == 'discard' or (answer == 'save' and self.save_document() is True)

    def load_project(self,project):
        if not self.ready(): return False
        if protected(project.root): raise ValueError('Abra uma cópia de trabalho; este diretório é uma baseline protegida.')
        path = project.file(project.source); text = path.read_bytes().decode('utf-8')
        controller = Controller(project)  # prepare all fallible reads before swapping context
        self.project, self.controller = project, controller
        self.current_file = path
        self.console.configure(state='normal'); self.console.delete('1.0','end'); self.console.configure(state='disabled')
        self.diagnostics.delete(0,'end'); self.diagnostic_messages.clear(); self.structured_diagnostics.clear()
        self.event_history.clear(); self.editor.text.configure(state='normal'); self.editor.load(text)
        self.refresh_tree(); self.refresh_artifacts(); self.show_file_name(); self.update_buttons()
        return True

    def refresh_tree(self):
        self.files.delete(*self.files.get_children())
        if not self.project: return
        self.project_label.configure(text=self.project.name+'\n'+str(self.project.root)+'\nPrincipal: '+self.project.source)
        for path in self.project.source_files():
            relative = str(path.relative_to(self.project.root))
            self.files.insert('', 'end', iid=relative, text=relative+(' [principal]' if relative==self.project.source else ''))
        self.files.insert('', 'end', iid='@libraries', text='Bibliotecas',open=True)
        for name in self.project.libraries: self.files.insert('@libraries','end',iid='@library:'+name,text=name)
        if self.current_file and self.current_file.is_relative_to(self.project.root):
            relative=str(self.current_file.relative_to(self.project.root))
            if self.files.exists(relative): self.files.selection_set(relative)

    def new_project(self,folder=None):
        if not self.ready() or not self.discard_or_save(): return
        def create(v): return self.load_project(Project.create(directory(v['directory']),v['name'],v['filename'],v['template']))
        return self.form('new_project','Novo projeto', [('name','Nome do projeto','NovoProjeto',None),('directory','Diretório do projeto',str(Path.home()/'occam-projects/NovoProjeto'),None),('filename','Nome do fonte','programa.occ',None),('target','Processador','T425',['T425']),('template','Template','hello',['hello','empty'])],create,'Criar projeto')

    def open_project(self,path=None):
        if not self.ready() or not self.discard_or_save(): return
        if path: return self.safe(lambda:self.load_project(Project.open(path)))
        return self.form('open_project','Abrir projeto existente',[('path','Arquivo de projeto',str(self.project.path) if self.project else str(Path.home()/'occam-visual-builder/examples/hello/project.occam.json'),None)],lambda v:self.load_project(Project.open(v['path'])),'Abrir')

    def save_document(self):
        if not self.current_file: return False
        def save():
            if self.controller and self.controller.busy: raise ValueError('Pare a execução antes de salvar.')
            data=self.editor.value().encode('utf-8')
            if self.project:
                with project_lock(self.project): atomic_bytes(self.current_file,data)
            else: atomic_bytes(self.current_file,data)
            self.editor.modified=False; self.editor.text.edit_modified(False)
            if self.controller: self.controller.invalidate()
            self.show_file_name(); self.update_buttons(); return True
        return self.safe(save)

    def save_project(self):
        if not self.ready(True): return False
        if self.editor.modified and self.save_document() is not True: return False
        return self.safe(lambda:(self.project._commit(self.project.data(),{}),True)[1])

    def save_as(self,folder=None):
        if not self.ready() or not self.current_file: return
        old=self.current_file
        def save(v):
            target=directory(v['directory'])/filename(v['filename'],old.suffix)
            if self.project and target.is_relative_to(self.project.root) and '.ovb' in target.relative_to(self.project.root).parts: raise ValueError('Não salve documentos no diretório de build.')
            if target.exists() and choice(self,'overwrite','Substituir arquivo?',str(target),[('yes','Substituir'),('no','Não')])!='yes': return False
            content=self.editor.value().encode('utf-8')
            if self.project and target.is_relative_to(self.project.root):
                self.project.copy_document(old,target,content)
            else:
                answer=choice(self,'external','Documento externo','Salvar uma cópia externa mantém o fonte principal do projeto. Build fica desabilitado enquanto o documento externo estiver ativo.',[('external','Salvar documento externo'),('cancel','Cancelar')])
                if answer!='external': return False
                atomic_bytes(target,content)
            if self.controller: self.controller.invalidate()
            self.open_file(target); self.refresh_tree(); return True
        return self.form('save_as','Salvar arquivo como',[('filename','Nome do arquivo',old.name,None),('directory','Diretório',str(old.parent),None)],save,'Salvar')

    def save_project_as(self):
        if not self.ready(True) or not self.discard_or_save(): return
        def save(v): return self.load_project(self.project.save_as(directory(v['directory']),v['name']))
        return self.form('save_project_as','Salvar projeto como',[('name','Nome do projeto',self.project.name+'Copia',None),('directory','Novo diretório',str(self.project.root.with_name(self.project.root.name+'Copia')),None)],save,'Salvar cópia')

    def rename_project(self):
        if not self.ready(True) or not self.discard_or_save(): return
        def rename(v):
            self.project.rename(v['name']); self.controller.invalidate(); self.refresh_tree(); self.show_file_name(); return True
        return self.form('rename_project','Renomear projeto (nome lógico)',[('name','Nome do projeto',self.project.name,None)],rename)

    def close_project(self):
        if not self.ready() or not self.discard_or_save(): return
        self.project=None; self.controller=None; self.current_file=None
        self.editor.load(''); self.editor.text.configure(state='disabled')
        self.files.delete(*self.files.get_children()); self.artifacts.delete(*self.artifacts.get_children())
        self.project_label.configure(text='Nenhum projeto aberto'); self.diagnostics.delete(0,'end'); self.diagnostic_messages.clear(); self.structured_diagnostics.clear()
        self.console.configure(state='normal'); self.console.delete('1.0','end'); self.console.configure(state='disabled')
        self.status.set('IDLE · Nenhum projeto aberto'); self.show_file_name(); self.update_buttons()
        return True

    def open_file(self,path):
        path=Path(path).expanduser().resolve(); content=path.read_bytes().decode('utf-8')
        self.current_file=path; self.editor.text.configure(state='normal'); self.editor.load(content)
        self.show_file_name(); self.update_buttons(); return True

    def open_document(self):
        if not self.ready() or not self.discard_or_save(): return
        return self.form('open_file','Abrir arquivo existente',[('path','Arquivo',str(self.current_file or (self.project.root if self.project else Path.home())),None)],lambda v:self.open_file(v['path']),'Abrir')

    def new_file(self):
        if not self.ready(True) or not self.discard_or_save(): return
        def create(v):
            target=directory(v['directory'])/filename(v['filename']); target.relative_to(self.project.root)
            if target.exists(): raise ValueError('Arquivo já existe; escolha outro nome.')
            if '.ovb' in target.relative_to(self.project.root).parts: raise ValueError('Não crie fontes no diretório de build.')
            with project_lock(self.project): atomic_bytes(target,b'')
            self.controller.invalidate(); self.open_file(target); self.refresh_tree(); return True
        return self.form('new_file','Novo arquivo OCCAM',[('filename','Nome do arquivo','novo.occ',None),('directory','Diretório no projeto',str(self.project.root),None)],create,'Criar arquivo')

    def rename_file(self):
        if not self.ready(True) or not self.current_file or not self.discard_or_save(): return
        old=self.current_file
        def rename(v):
            target=old.with_name(filename(v['filename'],old.suffix))
            self.project.rename_file(old,target); self.controller.invalidate(); self.open_file(target); self.refresh_tree(); return True
        return self.form('rename_file','Renomear arquivo',[('filename','Novo nome',old.name,None)],rename)

    def delete_file(self):
        if not self.ready(True) or not self.current_file or not self.discard_or_save(): return
        def delete():
            p=self.current_file; p.relative_to(self.project.root)
            if protected(p) or p in [self.project.file(self.project.source),self.project.file(self.project.configuration)]: raise ValueError('Não exclua o fonte principal ou a configuração ativa; selecione outro primeiro.')
            if p.suffix.lower() not in {'.occ','.inc','.pgm'}: raise ValueError('Arquivo protegido.')
            if choice(self,'delete','Excluir arquivo?',str(p),[('yes','Excluir'),('no','Cancelar')])!='yes': return False
            with project_lock(self.project): transaction({},[p])
            self.controller.invalidate(); self.current_file=None; self.editor.load(''); self.editor.text.configure(state='disabled'); self.refresh_tree(); self.show_file_name(); return True
        return self.safe(delete)

    def close_document(self):
        if not self.ready() or not self.discard_or_save(): return
        self.current_file=None; self.editor.load(''); self.editor.text.configure(state='disabled'); self.show_file_name(); self.update_buttons(); return True

    def select_file(self,event=None):
        if not self.project or not self.files.selection() or not self.ready(): return
        name=self.files.selection()[0]
        if name.startswith('@'): return
        p=self.project.file(name)
        if p.is_file() and p!=self.current_file:
            if self.discard_or_save(): self.safe(lambda:self.open_file(p))
            elif self.current_file and self.current_file.is_relative_to(self.project.root):
                current=str(self.current_file.relative_to(self.project.root))
                if self.files.exists(current): self.files.selection_set(current)

    def show_file_name(self):
        name=str(self.current_file) if self.current_file else 'Nenhum documento'
        if self.current_file and self.project and self.current_file.is_relative_to(self.project.root): name=str(self.current_file.relative_to(self.project.root))
        mark=' • modificado' if self.editor.modified else ''
        self.file_label.configure(text=name+mark)
        if hasattr(self,'document_tabs'): self.document_tabs.tab(self.document_panel,text=(self.current_file.name if self.current_file else 'Nenhum documento')+(' *' if self.editor.modified else ''))
        self.root.title('OCCAM Visual Builder'+(' · '+self.project.name if self.project else '')+' · '+name+mark)

    def build(self):
        if not self.ready(True): return
        if not self.current_file or not self.current_file.is_relative_to(self.project.root): self.diagnostic('Abra um documento do projeto antes de compilar.'); return
        if self.save_project() is not True: return
        # Each build has a fresh diagnostics view; historical raw logs stay on disk.
        self.diagnostics.delete(0,'end'); self.diagnostic_messages.clear(); self.structured_diagnostics.clear()
        self.safe(self.controller.build)

    def choose_source(self):
        if not self.ready(True) or not self.discard_or_save(): return
        def select(v):
            self.project.set_main(Path(v['path']),v['entry']); self.controller.invalidate(); self.refresh_tree(); return True
        return self.form('main_source','Selecionar fonte principal',[('path','Fonte OCCAM',str(self.current_file or self.project.file(self.project.source)),None),('entry','Procedimento de entrada',self.project.entry_procedure,None)],select)

    def choose_config(self):
        if not self.ready(True) or not self.discard_or_save(): return
        def select(v):
            p=Path(v['path']).resolve(); relative=str(p.relative_to(self.project.root))
            if not p.is_file() or p.suffix.lower()!='.pgm': raise ValueError('Selecione um PGM existente no projeto.')
            data=self.project.data(); data['configuration']=relative; self.project._commit(data,{})
            self.controller.invalidate(); self.refresh_tree(); return True
        return self.form('configuration','Selecionar configuração existente',[('path','Arquivo PGM',str(self.project.file(self.project.configuration)),None)],select)

    def update_buttons(self):
        active=self.project is not None; busy=bool(self.controller and self.controller.busy)
        doc=self.current_file is not None
        external=bool(doc and active and not self.current_file.is_relative_to(self.project.root))
        for key,button in self.buttons.items():
            enabled=not busy
            if key in ['build','clean']: enabled=active and not busy and (key!='build' or (doc and not external))
            if key in ['save','saveas']: enabled=doc and not busy
            if key=='stop': enabled=busy
            if key=='run': enabled=bool(active and not busy and not external and doc and not self.editor.modified and self.controller.last_success)
            button.configure(state='normal' if enabled else 'disabled')
        for key,menu,index in getattr(self,'menu_entries',[]):
            enabled=not busy
            if key in ['save','saveas','rename_file','delete_file','close_document']: enabled=doc and not busy
            if key in ['save_project','save_project_as','rename_project','close_project','new_file','choose_source','choose_config','libraries','clean','build']: enabled=active and not busy
            if key=='build': enabled=enabled and doc and not external
            if key=='run': enabled=str(self.buttons['run'].cget('state'))=='normal'
            if key=='stop': enabled=busy
            menu.entryconfigure(index,state='normal' if enabled else 'disabled')

    def close(self):
        if self.controller and self.controller.busy:
            answer=choice(self,'exit_busy','Execução ativa','Cancelar somente a execução atual e fechar?', [('stop','Parar e fechar'),('cancel','Cancelar')])
            if answer!='stop': return
            owned=self.controller; owned.stop()
            def finish():
                if owned.busy: self.root.after(100,finish)
                elif self.discard_or_save(): self.root.destroy()
            self.root.after(100,finish); return
        if self.discard_or_save(): self.root.destroy()

    def choose_libraries(self):
        if not self.ready(True): return
        dialog=Form(self,'libraries','Bibliotecas INMOS — ordem de linkedição',[],lambda v:True,'Fechar')
        listing=tk.Listbox(dialog.window,width=70,height=10)
        listing.pack(before=dialog.window.winfo_children()[0],fill='both',expand=True,padx=15,pady=10)
        def refresh():
            listing.delete(0,'end')
            for name in self.project.libraries: listing.insert('end',name)
        def add():
            def selected(v):
                p=Path(v['path']).expanduser().resolve()
                if not p.is_file() or p.suffix.lower()!='.lib': raise ValueError('Selecione uma biblioteca .lib existente.')
                name=p.name
                if name.lower() in ['hostio.lib','convert.lib'] or name in self.project.libraries: return True
                data=self.project.data(); data['libraries']=list(self.project.libraries);data['extra_libraries']=dict(self.project.extra_libraries)
                if (ASSETS/name).exists():
                    if sha(p)!=sha(ASSETS/name): raise ValueError('Não substitua bibliotecas homologadas.')
                else: data['extra_libraries'][name]=str(p)
                data['libraries'].append(name); self.project._commit(data,{});self.controller.invalidate();refresh();return True
            self.form('library','Adicionar biblioteca existente',[('path','Biblioteca',str(ASSETS),None)],selected,'Adicionar')
        def remove():
            data=self.project.data();data['libraries']=list(self.project.libraries);data['extra_libraries']=dict(self.project.extra_libraries)
            for index in reversed(listing.curselection()):
                if index>1:
                    name=data['libraries'].pop(index);data['extra_libraries'].pop(name,None)
            self.project._commit(data,{});self.controller.invalidate();refresh()
        bar=ttk.Frame(dialog.window,padding=10);bar.pack()
        for key,label,callback in [('add','Adicionar',add),('remove','Remover selecionada',lambda:self.safe(remove))]:
            button=ttk.Button(bar,text=label,command=callback);button.pack(side='left',padx=5);dialog.buttons[key]=button
        refresh();dialog.listing=listing;return dialog.show()
