
(function(){
 let studentId=null, studentName='', studentNo='';
 const $=id=>document.getElementById(id);
 const labels={enrollment:'قيد الطالب',annual_result:'نتيجة سنوية',department_transfer:'توزيع على قسم',semester_registration:'تسجيل فصل',course_result:'نتيجة مقرر',warning:'إنذار أكاديمي',excuse:'عذر',suspension:'إيقاف قيد',status_change:'تغيير الحالة',graduation:'تخرج',other:'واقعة أخرى'};
 const safe=(v)=>String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
 function field(label,id,kind,placeholder){const wrap=document.createElement('div');wrap.className='field';const l=document.createElement('label');l.textContent=label;const el=kind==='select'?document.createElement('select'):document.createElement('input');el.id=id;if(kind==='date')el.type='date';if(kind==='number')el.type='number';if(placeholder)el.placeholder=placeholder;wrap.append(l,el);return wrap}
 function addUI(){
  const root=$('academicHistory');if(!root||root.dataset.ready)return;root.dataset.ready='1';
  root.innerHTML='';
  const card=document.createElement('div');card.className='card';
  const title=document.createElement('h2');title.textContent='السجل الأكاديمي التاريخي';
  const student=document.createElement('p');student.id='ahStudent';
  const form=document.createElement('div');form.className='form-grid';
  const type=field('نوع الواقعة','ahType','select');type.querySelector('select').innerHTML=Object.keys(labels).map(k=>'<option value="'+k+'">'+labels[k]+'</option>').join('');
  form.append(type,field('تاريخ الواقعة','ahDate','date'),field('العام الدراسي','ahYear','text','2025-2026'),field('الفصل الدراسي','ahSemester','text','الأول / الثاني / الصيفي'),field('عنوان الواقعة','ahTitle','text','وصف مختصر'),field('رقم القرار','ahDecision','text','رقم القرار'),field('تاريخ القرار','ahDecisionDate','date'),field('مرجع المستند','ahReference','text','رقم صادر / مرجع'),field('اسم الملف المصدر','ahFile','text','اسم الملف'),field('رقم الصف','ahRow','number'));
  const source=field('نوع المصدر','ahSource','select');source.querySelector('select').innerHTML='<option value="manual">إدخال يدوي</option><option value="decision">قرار رسمي</option><option value="excel">Excel</option><option value="legacy_import">سجل قديم</option>';
  const approval=field('حالة الاعتماد','ahApproval','select');approval.querySelector('select').innerHTML='<option value="unverified">غير متحقق</option><option value="pending">قيد المراجعة</option><option value="approved">معتمد</option><option value="rejected">مرفوض</option>';
  form.append(source,approval,field('سبب الإضافة أو التصحيح (مطلوب للنتائج)','ahReason','text','سبب موثق لا يقل عن 5 أحرف'));
  const detail=document.createElement('textarea');detail.id='ahDetails';detail.rows=4;detail.style.cssText='width:100%;padding:12px;border:1px solid #d5dee7;border-radius:9px;margin-top:12px';detail.placeholder='تفاصيل JSON مثل {"result":"ناجح","gpa":2.5,"earned_hours":30}';
  const actions=document.createElement('div');actions.className='actions';
  [['حفظ الواقعة',saveEvent],['تحديث السجل والبيان',loadHistory],['طباعة بيان الحالة',printStatement]].forEach(([t,fn])=>{const b=document.createElement('button');b.textContent=t;b.onclick=fn;actions.append(b)});
  const msg=document.createElement('p');msg.id='ahMessage';msg.className='message';
  const st=document.createElement('h3');st.textContent='بيان الحالة';
  const statement=document.createElement('pre');statement.id='ahStatement';statement.style.cssText='white-space:pre-wrap;line-height:2;font-family:Tahoma,Arial';
  const q=document.createElement('p');q.id='ahQuality';q.className='muted';
  const ev=document.createElement('div');ev.id='ahEvents';
  card.append(title,student,form,detail,actions,msg,st,statement,q,ev);root.append(card);
 }
 function apiCall(url,opts){return window.api(url,opts)}
 async function openStudent(row){
  try{const p=new URLSearchParams({page:String(window.currentPage||1),page_size:'25'});new FormData($('searchForm')).forEach((v,k)=>{if(v)p.set(k,v)});const data=await apiCall('/api/students?'+p);const index=Array.from($('studentRows').children).indexOf(row);const s=data.items[index];if(!s)return;
   studentId=s.id;studentName=s.full_name;studentNo=s.university_number;$('ahStudent').textContent='الطالب: '+studentName+' — الرقم الجامعي: '+studentNo;window.showView('academicHistory');loadHistory();
  }catch(e){alert(e.message)}
 }
 async function loadHistory(){if(!studentId)return;try{const [events,s]=await Promise.all([apiCall('/api/students/'+studentId+'/academic-events'),apiCall('/api/students/'+studentId+'/academic-statement')]);$('ahEvents').innerHTML='<div class="table-wrap"><table><thead><tr><th>التاريخ</th><th>الواقعة</th><th>العام/الفصل</th><th>المصدر</th><th>القرار</th><th>الاعتماد</th></tr></thead><tbody>'+events.map(e=>'<tr><td>'+safe(e.event_date||'غير متاح')+'</td><td>'+safe(e.title||labels[e.event_type]||e.event_type)+'</td><td>'+safe([e.academic_year,e.semester].filter(Boolean).join(' / '))+'</td><td>'+safe([e.source_type,e.source_file,e.source_row?'صف '+e.source_row:'',e.source_reference].filter(Boolean).join(' — ')||'غير محدد')+'</td><td>'+safe(e.decision_number||'—')+'</td><td>'+safe(e.approval_status)+'</td></tr>').join('')+'</tbody></table></div>';$('ahStatement').textContent=s.narrative;$('ahQuality').textContent='جودة البيانات: '+(s.data_quality==='complete'?'مكتملة':'تحتاج مراجعة')+' | النواقص: '+(s.missing_data.join('، ')||'لا يوجد')+' | التعارضات: '+s.conflicts.length}catch(e){$('ahMessage').textContent=e.message}}
 async function saveEvent(){if(!studentId)return;const v=id=>$(id).value;let details={};try{details=v('ahDetails').trim()?JSON.parse(v('ahDetails')):{}}catch(e){$('ahMessage').textContent='تفاصيل JSON غير صحيحة';return}const p={event_type:v('ahType'),event_date:v('ahDate')?v('ahDate')+'T00:00:00':null,academic_year:v('ahYear'),semester:v('ahSemester'),title:v('ahTitle'),details,source_type:v('ahSource'),source_reference:v('ahReference'),source_file:v('ahFile'),source_row:v('ahRow')?Number(v('ahRow')):null,decision_number:v('ahDecision'),decision_date:v('ahDecisionDate')?v('ahDecisionDate')+'T00:00:00':null,approval_status:v('ahApproval'),reason:v('ahReason')};try{const r=await apiCall('/api/students/'+studentId+'/academic-events',{method:'POST',body:JSON.stringify(p)});$('ahMessage').textContent=r.message;await loadHistory()}catch(e){$('ahMessage').textContent=e.message}}
 function printStatement(){if(!studentId)return;const w=window.open('','_blank');if(!w){$('ahMessage').textContent='اسمح بالنوافذ المنبثقة للطباعة';return}w.document.write('<html lang="ar" dir="rtl"><meta charset="utf-8"><title>بيان حالة طالب</title><style>body{font-family:Tahoma,Arial;padding:35px;line-height:2}h2{text-align:center}pre{white-space:pre-wrap;font-family:Tahoma,Arial}</style><body><h2>بيان حالة طالب</h2><p>الاسم: '+safe(studentName)+' — الرقم الجامعي: '+safe(studentNo)+'</p><pre>'+safe($('ahStatement').textContent)+'</pre><p>توقيع الموظف: ..................　 اعتماد: ..................</p></body></html>');w.document.close();w.focus();w.print()}
 document.addEventListener('DOMContentLoaded',()=>{addUI();const rows=$('studentRows');if(rows)rows.addEventListener('click',e=>{const tr=e.target.closest('tr');if(tr&&tr.children.length>1)openStudent(tr)})});
 window.addEventListener('load',addUI);
})();
