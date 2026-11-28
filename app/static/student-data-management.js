(() => {
  const $ = (id) => document.getElementById(id);
  const nav = document.querySelector(".nav");
  const main = document.querySelector(".main");
  if (!nav || !main || $("studentDataManagement")) return;
  const button = document.createElement("button");
  button.dataset.view = "studentDataManagement";
  button.dataset.icon = "✎";
  button.innerHTML = '<span class="nav-label">إدارة وتحديث البيانات</span>';
  nav.insertBefore(button, nav.querySelector('[data-view="students"]')?.nextSibling || null);

  const section = document.createElement("section");
  section.id = "studentDataManagement";
  section.className = "view";
  section.innerHTML = `
    <div class="card">
      <div class="section-head"><div><h2>إدارة وتحديث البيانات</h2><p class="muted">تعديل موثق، مراجعة النسخ السابقة، ومزامنة Excel دون تكرار الطلاب</p></div></div>
      <form id="sdmSearch" class="toolbar"><input name="q" placeholder="ابحث بالرقم الجامعي أو اسم الطالب" required><button>بحث</button></form>
      <p id="sdmMessage" class="message"></p>
      <div class="table-wrap"><table><thead><tr><th>الرقم الجامعي</th><th>اسم الطالب</th><th>المرحلة</th><th>الحالة</th><th>الإجراءات</th></tr></thead><tbody id="sdmRows"></tbody></table></div>
    </div>
    <div class="card" id="sdmEditor" hidden>
      <div class="section-head"><h2 id="sdmEditorTitle">تعديل بيانات الطالب</h2><button class="secondary" type="button" id="sdmClose">إغلاق</button></div>
      <form id="sdmForm">
        <input type="hidden" name="student_id">
        <div class="form-grid">
          <div class="field"><label>الرقم الجامعي</label><input name="university_number" disabled></div>
          <div class="field"><label>اسم الطالب</label><input name="full_name" required></div>
          <div class="field"><label>المرحلة</label><select name="academic_stage"><option value="preparatory">إعدادي</option><option value="department">مرحلة القسم</option></select></div>
          <div class="field"><label>القسم</label><select name="department_id"><option value="">بدون قسم</option></select></div>
          <div class="field"><label>العام الدراسي</label><input name="academic_year"></div>
          <div class="field"><label>الحالة</label><select name="student_status"><option value="active">مقيد</option><option value="suspended">موقوف</option><option value="withdrawn">منسحب</option><option value="graduated">خريج</option><option value="dismissed">مفصول</option></select></div>
          <div class="field"><label>الجنسية</label><input name="nationality"></div>
          <div class="field"><label>الرقم القومي</label><input name="national_id"></div>
          <div class="field"><label>الهاتف</label><input name="phone"></div>
          <div class="field"><label>البريد الإلكتروني</label><input name="email" type="email"></div>
          <div class="field" style="grid-column:1/-1"><label>العنوان</label><input name="address"></div>
          <div class="field" style="grid-column:1/-1"><label>سبب التعديل (إلزامي)</label><input name="reason" required minlength="5" placeholder="مثال: بناءً على طلب الطالب والمستند المرفق"></div>
          <div class="field" style="grid-column:1/-1"><label>مرجع المستند المؤيد</label><input name="source_reference" placeholder="رقم الطلب أو القرار أو اسم المستند"></div>
        </div>
        <div class="actions"><button>معاينة واعتماد التعديلات</button><button type="button" class="secondary" id="sdmAcademic">السجل الأكاديمي</button><button type="button" class="secondary" id="sdmHistory">سجل التعديلات</button><button type="button" class="secondary" id="sdmFinance">الحركات المالية</button><button type="button" class="danger admin-only" id="sdmArchive">أرشفة الملف</button></div>
      </form>
      <div id="sdmDiff" class="card" hidden></div>
      <div id="sdmAcademicPanel" class="card" hidden></div><div id="sdmHistoryPanel" class="card" hidden></div>
      <div id="sdmFinancePanel" class="card" hidden></div>
    </div>
    <div class="card">
      <h2>تحديث جماعي من Excel</h2>
      <p class="muted">يطابق النظام الطلاب بالرقم الجامعي، ويعرض الإضافة والتعديل والبيانات التي لم تتغير قبل أي اعتماد.</p>
      <form id="sdmImportForm" class="form-grid"><div class="field"><label>ملف Excel (.xlsx)</label><input name="file" type="file" accept=".xlsx" required></div><div class="field"><label>سبب التحديث</label><input name="reason" required minlength="5" placeholder="سبب التحديث ومصدره"></div><div class="field"><label>نطاق الاعتماد</label><select name="mode"><option value="both">إضافة الجديد وتحديث الموجود</option><option value="update_existing">تحديث الموجود فقط</option><option value="insert_new">إضافة الجديد فقط</option></select></div><div class="field" style="align-self:end"><button>معاينة ملف Excel</button></div></form>
      <div id="sdmImportSummary" class="message"></div>
      <div class="table-wrap"><table><thead><tr><th>صف Excel</th><th>الرقم الجامعي</th><th>العملية</th><th>الاختلافات</th><th>الأخطاء</th></tr></thead><tbody id="sdmImportRows"></tbody></table></div>
      <div class="actions"><button id="sdmImportCommit" disabled>اعتماد التحديثات المعروضة</button></div>
    </div>`;
  main.appendChild(section);

  let currentStudent = null, importPreview = null, pendingSnapshot = null;
  const escapeHtml = v => String(v ?? "").replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
  const msg = (text, error=false) => { $("sdmMessage").textContent=text; $("sdmMessage").className="message"+(error?" error":""); };
  async function api(url, options={}) {
    const headers = {Authorization:"Bearer "+token, ...(options.headers||{})};
    const response = await fetch(url,{...options,headers});
    const body = await response.json().catch(()=>({}));
    if (!response.ok) throw new Error(typeof body.detail==="string" ? body.detail : body.detail?.message || "تعذر تنفيذ العملية");
    return body;
  }
  async function loadDepartments() {
    const ds = await api("/api/departments");
    const select = $("sdmForm").elements.department_id;
    select.innerHTML='<option value="">بدون قسم</option>'+ds.filter(d=>d.is_active).map(d=>'<option value="'+d.id+'">'+escapeHtml(d.name)+'</option>').join("");
  }
  async function searchStudents(q) {
    const data = await api("/api/students?q="+encodeURIComponent(q)+"&page_size=100");
    $("sdmRows").innerHTML=data.items.map(s=>'<tr><td>'+escapeHtml(s.university_number)+'</td><td>'+escapeHtml(s.full_name)+'</td><td>'+ (s.academic_stage==="preparatory"?"إعدادي":"قسم")+'</td><td>'+escapeHtml(s.student_status)+'</td><td><button type="button" data-edit="'+s.id+'">فتح الملف وتعديله</button></td></tr>').join("") || '<tr><td colspan="5" class="empty">لا توجد نتائج</td></tr>';
  }
  async function openStudent(id) {
    try {
      const [base, profile] = await Promise.all([api("/api/students/"+id),api("/api/students/"+id+"/managed")]);
      currentStudent=base; pendingSnapshot=null;
      const f=$("sdmForm"); f.reset(); f.elements.student_id.value=id;
      Object.keys(profile).forEach(k=>{if(f.elements[k]) f.elements[k].value=profile[k]??"";});
      f.elements.university_number.value=base.university_number;
      $("sdmEditor").hidden=false; $("sdmDiff").hidden=true; $("sdmHistoryPanel").hidden=true; $("sdmFinancePanel").hidden=true;
      $("sdmEditorTitle").textContent="تعديل ملف الطالب: "+base.full_name;
      $("sdmEditor").scrollIntoView({behavior:"smooth",block:"start"});
    } catch(e){msg(e.message,true);}
  }
  function readSnapshot() {
    const f=$("sdmForm");
    return {full_name:f.elements.full_name.value.trim(),academic_stage:f.elements.academic_stage.value,
      department_id:f.elements.department_id.value?Number(f.elements.department_id.value):null,
      academic_year:f.elements.academic_year.value.trim(),student_status:f.elements.student_status.value,
      nationality:f.elements.nationality.value.trim(),national_id:f.elements.national_id.value.trim(),
      address:f.elements.address.value.trim(),phone:f.elements.phone.value.trim(),email:f.elements.email.value.trim()};
  }
  function differences(oldData,newData) {
    const labels={full_name:"الاسم",academic_stage:"المرحلة",department_id:"القسم",academic_year:"العام الدراسي",student_status:"الحالة",nationality:"الجنسية",national_id:"الرقم القومي",address:"العنوان",phone:"الهاتف",email:"البريد الإلكتروني"};
    return Object.keys(labels).filter(k=>(oldData[k]??"")!==(newData[k]??"")).map(k=>'<tr><td>'+labels[k]+'</td><td>'+escapeHtml(oldData[k]??"—")+'</td><td>'+escapeHtml(newData[k]??"—")+'</td></tr>').join("");
  }
  $("sdmSearch").onsubmit=async e=>{e.preventDefault();try{await searchStudents(new FormData(e.target).get("q"));}catch(x){msg(x.message,true);}};
  $("sdmRows").onclick=e=>{const b=e.target.closest("[data-edit]");if(b)openStudent(b.dataset.edit);};
  $("sdmClose").onclick=()=>{$("sdmEditor").hidden=true;};
  $("sdmForm").onsubmit=async e=>{
    e.preventDefault();
    const f=e.target, snapshot=readSnapshot(), reason=f.elements.reason.value.trim();
    if(!reason){msg("سبب التعديل مطلوب",true);return;}
    try{
      const old=await api("/api/students/"+currentStudent.id+"/managed");
      const rows=differences(old,snapshot);
      if(!rows){msg("لا توجد تغييرات جديدة");return;}
      $("sdmDiff").innerHTML='<h2>معاينة التغييرات قبل الاعتماد</h2><div class="table-wrap"><table><thead><tr><th>البيان</th><th>قبل التعديل</th><th>بعد التعديل</th></tr></thead><tbody>'+rows+'</tbody></table></div><p class="muted">السبب: '+escapeHtml(reason)+'</p><div class="actions"><button type="button" id="sdmConfirm">تأكيد واعتماد</button><button type="button" class="secondary" id="sdmCancel">إلغاء</button></div>';
      $("sdmDiff").hidden=false; pendingSnapshot={...snapshot,reason,source_reference:f.elements.source_reference.value.trim()};
      $("sdmConfirm").onclick=async()=>{
        try{await api("/api/students/"+currentStudent.id+"/managed",{method:"PATCH",headers:{"Content-Type":"application/json"},body:JSON.stringify(pendingSnapshot)});
          msg("تم اعتماد التعديل وحفظ النسخة السابقة وبيانات الموظف والسبب.");$("sdmDiff").hidden=true;await openStudent(currentStudent.id);await searchStudents(currentStudent.university_number);
        }catch(x){msg(x.message,true);}
      };
      $("sdmCancel").onclick=()=>$("sdmDiff").hidden=true;
    }catch(x){msg(x.message,true);}
  };

  $("sdmAcademic").onclick=async()=>{
    try{
      const [events,statement,me]=await Promise.all([
        api("/api/students/"+currentStudent.id+"/academic-events"),
        api("/api/students/"+currentStudent.id+"/academic-statement"),api("/api/me")
      ]);
      const canReview=me.role==="super_admin";
      const types={enrollment:"قيد",annual_result:"نتيجة سنوية",department_transfer:"توزيع على قسم",semester_registration:"تسجيل فصل",course_result:"نتيجة مادة",warning:"إنذار",excuse:"عذر",suspension:"إيقاف قيد",status_change:"تغيير حالة",graduation:"تخرج",other:"واقعة أخرى"};
      $("sdmAcademicPanel").innerHTML=`
        <h2>السجل الأكاديمي الكامل</h2>
        <p class="muted">تُحفظ الوقائع كسجل تاريخي. تصحيح واقعة سابقة يتم بإضافة واقعة تصحيح جديدة، ولا تُمحى النسخة الأصلية.</p>
        <div class="card"><h3>ملخص البيان الأكاديمي</h3><p>${escapeHtml(statement.data_quality==="complete"?"البيانات الأساسية مكتملة وفق الوقائع المتاحة":"توجد بيانات تاريخية تحتاج إلى استكمال أو مراجعة")}</p><p>${escapeHtml((statement.missing_data||[]).join("، ")||"لا توجد عناصر استكمال معروفة")}</p><pre style="white-space:pre-wrap;font-family:inherit">${escapeHtml(statement.narrative)}</pre></div>
        <form id="sdmAcademicForm" class="form-grid">
          <div class="field"><label>نوع الواقعة</label><select name="event_type">${Object.entries(types).map(([k,v])=>'<option value="'+k+'">'+v+'</option>').join("")}</select></div>
          <div class="field"><label>تاريخ الواقعة</label><input name="event_date" type="date"></div>
          <div class="field"><label>العام الدراسي</label><input name="academic_year" placeholder="2026-2027"></div>
          <div class="field"><label>الفصل الدراسي</label><select name="semester"><option value="">غير محدد</option><option>الأول</option><option>الثاني</option><option>الصيفي</option></select></div>
          <div class="field"><label>عنوان الواقعة / اسم المادة</label><input name="title" required></div>
          <div class="field"><label>التقدير أو النتيجة</label><input name="result" placeholder="ناجح، راسب، جيد جدًا..."></div>
          <div class="field"><label>الدرجة</label><input name="grade" type="number" min="0" max="100" step="0.01"></div>
          <div class="field"><label>الساعات المعتمدة للمادة</label><input name="credit_hours" type="number" min="0" max="100" step="0.5"></div>
          <div class="field"><label>الساعات المجتازة (تراكمي)</label><input name="earned_hours" type="number" min="0" step="0.5"></div>
          <div class="field"><label>المعدل التراكمي GPA</label><input name="gpa" type="number" min="0" step="0.01"></div>
          <div class="field"><label>مستوى الإنذار</label><select name="level"><option value="">—</option><option>أول</option><option>ثانٍ</option><option>نهائي</option></select></div>
          <div class="field"><label>حالة الاعتماد</label><select name="approval_status"><option value="unverified">غير متحقق</option><option value="pending">قيد الاعتماد</option>${canReview?'<option value="approved">معتمد</option><option value="rejected">مرفوض</option>':""}</select></div>
          <div class="field"><label>رقم القرار / المحضر</label><input name="decision_number"></div>
          <div class="field"><label>تاريخ القرار</label><input name="decision_date" type="date"></div>
          <div class="field"><label>مرجع المصدر (كشف/قرار)</label><input name="source_reference" required></div>
          <div class="field"><label>اسم ملف المصدر إن وجد</label><input name="source_file"></div>
          <div class="field" style="grid-column:1/-1"><label>تفاصيل إضافية</label><textarea name="extra_details" rows="2"></textarea></div>
          <div class="field" style="grid-column:1/-1"><label>سبب الإضافة أو التصحيح</label><input name="reason" required minlength="5"></div>
          <div class="field" style="align-self:end"><button>حفظ الواقعة في السجل التاريخي</button></div>
        </form>
        <h3>الوقائع المسجلة</h3>
        <div class="table-wrap"><table><thead><tr><th>التاريخ</th><th>العام/الفصل</th><th>النوع</th><th>العنوان</th><th>النتيجة</th><th>الدرجة</th><th>الساعات</th><th>الاعتماد</th><th>المصدر</th><th>المراجعة</th></tr></thead><tbody>${events.map(x=>'<tr><td>'+escapeHtml(x.event_date||"—")+'</td><td>'+escapeHtml(x.academic_year)+' / '+escapeHtml(x.semester)+'</td><td>'+escapeHtml(types[x.event_type]||x.event_type)+'</td><td>'+escapeHtml(x.title)+'</td><td>'+escapeHtml(x.details.result??"—")+'</td><td>'+escapeHtml(x.details.grade??"—")+'</td><td>'+escapeHtml(x.details.credit_hours??"—")+'</td><td>'+escapeHtml(x.approval_status)+'</td><td>'+escapeHtml(x.source_reference||x.source_file||"—")+'</td><td>'+(canReview && !["approved","rejected"].includes(x.approval_status)?'<button type="button" data-review="'+x.id+'">مراجعة واعتماد</button>':'—')+'</td></tr>').join("")||'<tr><td colspan="10">لا توجد وقائع أكاديمية مسجلة</td></tr>'}</tbody></table></div>`;
      $("sdmAcademicPanel").hidden=false;
      $("sdmAcademicPanel").onclick=async ev=>{
        const b=ev.target.closest("[data-review]");if(!b)return;
        const decision=prompt("اكتب approved للاعتماد أو rejected للرفض:");
        if(!["approved","rejected"].includes(decision))return;
        const reason=prompt("سبب قرار المراجعة (إلزامي):");
        if(!reason||reason.trim().length<5)return;
        try{
          const r=await api("/api/students/"+currentStudent.id+"/academic-events/"+b.dataset.review+"/review",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({approval_status:decision,reason})});
          msg(r.message);$("sdmAcademic").click();
        }catch(x){msg(x.message,true);}
      };
      $("sdmAcademicForm").onsubmit=async e=>{
        e.preventDefault();const f=e.target, v=Object.fromEntries(new FormData(f));
        const details={};["result","grade","credit_hours","earned_hours","gpa","level"].forEach(k=>{if(v[k]!=="")details[k]=["grade","credit_hours","earned_hours","gpa"].includes(k)?Number(v[k]):v[k];});
        if(v.extra_details)details.notes=v.extra_details;
        const payload={event_type:v.event_type,event_date:v.event_date?new Date(v.event_date+"T12:00:00").toISOString():null,academic_year:v.academic_year,semester:v.semester,title:v.title,details,source_type:"manual",source_reference:v.source_reference,source_file:v.source_file,decision_number:v.decision_number,decision_date:v.decision_date?new Date(v.decision_date+"T12:00:00").toISOString():null,approval_status:v.approval_status,reason:v.reason};
        try{const r=await api("/api/students/"+currentStudent.id+"/academic-events",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(payload)});msg(r.message);$("sdmAcademic").click();}
        catch(x){msg(x.message,true);}
      };
    }catch(x){msg(x.message,true);}
  };

  $("sdmHistory").onclick=async()=>{
    try{
      const rows=await api("/api/students/"+currentStudent.id+"/change-history");
      $("sdmHistoryPanel").innerHTML='<h2>سجل التعديلات</h2>'+rows.map(x=>{
        let old={},next={};try{old=JSON.parse(x.old_value||"{}");next=JSON.parse(x.new_value||"{}");}catch(_){}
        const keys=[...new Set([...Object.keys(old),...Object.keys(next)])].filter(k=>JSON.stringify(old[k])!==JSON.stringify(next[k]));
        return '<div class="card"><b>'+escapeHtml(x.employee)+'</b> · '+escapeHtml(x.created_at)+'<p>'+escapeHtml(x.reason||"—")+'</p><div class="table-wrap"><table><thead><tr><th>البيان</th><th>قبل</th><th>بعد</th></tr></thead><tbody>'+keys.map(k=>'<tr><td>'+escapeHtml(k)+'</td><td>'+escapeHtml(old[k]??"—")+'</td><td>'+escapeHtml(next[k]??"—")+'</td></tr>').join("")+'</tbody></table></div>'+(x.old_value?'<button type="button" class="secondary" data-restore="'+x.id+'">استعادة هذه النسخة السابقة</button>':"")+'</div>';
      }).join("")||'<p class="muted">لا توجد تعديلات مسجلة</p>';
      $("sdmHistoryPanel").hidden=false;
    }catch(x){msg(x.message,true);}
  };
  $("sdmHistoryPanel").onclick=async e=>{
    const b=e.target.closest("[data-restore]");if(!b)return;
    const reason=prompt("اكتب سبب استعادة النسخة السابقة (إلزامي):");if(!reason||reason.trim().length<5)return;
    try{await api("/api/students/"+currentStudent.id+"/change-history/"+b.dataset.restore+"/restore",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({reason})});msg("تمت الاستعادة مع تسجيل عملية جديدة.");await openStudent(currentStudent.id);await searchStudents(currentStudent.university_number);}catch(x){msg(x.message,true);}
  };
  $("sdmFinance").onclick=async()=>{
    try{
      const rows=await api("/api/students/"+currentStudent.id+"/finance");
      $("sdmFinancePanel").innerHTML='<h2>الحركات المالية المسجلة</h2><form id="sdmFinanceForm" class="form-grid"><div class="field"><label>نوع الحركة</label><select name="record_type"><option value="fee">رسوم</option><option value="discount">خصم</option><option value="payment">سداد</option><option value="receipt">إيصال</option><option value="adjustment">تسوية</option></select></div><div class="field"><label>المبلغ</label><input name="amount" type="number" min="0" step="0.01" required></div><div class="field"><label>العام الدراسي</label><input name="academic_year"></div><div class="field"><label>رقم الإيصال/المرجع</label><input name="reference_number"></div><div class="field"><label>اسم المستند المؤيد</label><input name="attachment_name"></div><div class="field"><label>ملاحظات</label><input name="note"></div><div class="field" style="align-self:end"><button>تسجيل الحركة</button></div></form><div class="table-wrap"><table><thead><tr><th>النوع</th><th>المبلغ</th><th>العام</th><th>المرجع</th><th>التاريخ</th></tr></thead><tbody>'+rows.map(x=>'<tr><td>'+escapeHtml(x.record_type)+'</td><td>'+escapeHtml(x.amount)+'</td><td>'+escapeHtml(x.academic_year)+'</td><td>'+escapeHtml(x.reference_number)+'</td><td>'+escapeHtml(x.created_at)+'</td></tr>').join("")+'</tbody></table></div>';
      $("sdmFinancePanel").hidden=false;
      $("sdmFinanceForm").onsubmit=async e=>{e.preventDefault();const data=Object.fromEntries(new FormData(e.target));try{await api("/api/students/"+currentStudent.id+"/finance",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(data)});$("sdmFinance").click();msg("تم تسجيل الحركة المالية.");}catch(x){msg(x.message,true);}};
    }catch(x){msg(x.message,true);}
  };

  $("sdmDocuments").onclick=async()=>{
    try{
      const rows=await api("/api/students/"+currentStudent.id+"/documents");
      $("sdmDocumentsPanel").innerHTML='<h2>المستندات المؤيدة</h2><form id="sdmDocumentForm" class="form-grid"><div class="field"><label>اختر المستند</label><input name="file" type="file" required></div><div class="field"><label>وصف المستند</label><input name="description" placeholder="قرار، طلب، شهادة..."></div><div class="field" style="align-self:end"><button>رفع وحفظ المستند</button></div></form><div class="table-wrap"><table><thead><tr><th>اسم الملف</th><th>الوصف</th><th>تاريخ الإرفاق</th><th>تنزيل</th></tr></thead><tbody>'+rows.map(x=>'<tr><td>'+escapeHtml(x.filename)+'</td><td>'+escapeHtml(x.description)+'</td><td>'+escapeHtml(x.created_at)+'</td><td><a href="'+escapeHtml(x.download_url)+'" target="_blank">تنزيل</a></td></tr>').join("")+'</tbody></table></div>';
      $("sdmDocumentsPanel").hidden=false;
      $("sdmDocumentsPanel").onclick=async ev=>{
        const link=ev.target.closest("a[href*='/download']");if(!link)return;
        ev.preventDefault();
        try{const response=await fetch(link.href,{headers:{Authorization:"Bearer "+token}});if(!response.ok)throw Error("تعذر تنزيل المستند");const blob=await response.blob();const url=URL.createObjectURL(blob);const a=document.createElement("a");a.href=url;a.download=link.closest("tr").querySelector("td").textContent;a.click();URL.revokeObjectURL(url);}catch(err){msg(err.message,true);}
      };
      $("sdmDocumentForm").onsubmit=async e=>{
        e.preventDefault();const fd=new FormData(e.target);
        try{await api("/api/students/"+currentStudent.id+"/documents",{method:"POST",body:fd});$("sdmDocuments").click();msg("تم حفظ المستند داخل قاعدة البيانات.");}
        catch(x){msg(x.message,true);}
      };
    }catch(x){msg(x.message,true);}
  };

  $("sdmArchive").onclick=async()=>{
    const reason=prompt("سبب أرشفة ملف الطالب. لن يتم حذف السجل نهائيًا:");
    if(!reason||reason.trim().length<5)return;
    try{await api("/api/students/"+currentStudent.id+"/archive",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({reason})});msg("تمت أرشفة الملف دون حذف بياناته.");$("sdmEditor").hidden=true;}catch(x){msg(x.message,true);}
  };
  $("sdmImportForm").onsubmit=async e=>{
    e.preventDefault();importPreview=null;$("sdmImportCommit").disabled=true;
    const f=e.target.elements.file.files[0];if(!f)return;
    const fd=new FormData();fd.append("file",f);
    try{
      const data=await api("/api/students/import/sync-preview",{method:"POST",body:fd});importPreview=data;
      $("sdmImportSummary").textContent='الصفوف: '+data.total_rows+' | إضافة: '+data.create_count+' | تحديث: '+data.update_count+' | دون تغيير: '+data.unchanged_count+' | أخطاء: '+data.error_count+' — '+data.note;
      $("sdmImportRows").innerHTML=data.rows.map(x=>'<tr><td>'+x.row_number+'</td><td>'+escapeHtml(x.new.university_number)+'</td><td>'+({create:"إضافة",update:"تحديث",unchanged:"دون تغيير"}[x.action])+'</td><td>'+x.differences.map(d=>escapeHtml(d.field)+': '+escapeHtml(d.old??"—")+' ← '+escapeHtml(d.new??"—")).join("<br>")+'</td><td class="preview-errors">'+x.errors.map(escapeHtml).join("، ")+'</td></tr>').join("");
      $("sdmImportCommit").disabled=data.error_count>0||!data.rows.length;
    }catch(x){$("sdmImportSummary").textContent=x.message;$("sdmImportSummary").className="message error";}
  };
  $("sdmImportCommit").onclick=async()=>{
    if(!importPreview)return;
    const f=$("sdmImportForm"),reason=f.elements.reason.value.trim(),mode=f.elements.mode.value;
    if(reason.length<5){$("sdmImportSummary").textContent="سبب التحديث مطلوب";return;}
    if(!confirm("سيتم اعتماد التغييرات المعروضة فقط. هل راجعت المعاينة وتوافق؟"))return;
    const rows=importPreview.rows.filter(x=>!x.errors.length && (mode==="both" || (mode==="insert_new"&&x.action==="create") || (mode==="update_existing"&&x.action!=="create"))).map(x=>x.new);
    try{
      const result=await api("/api/students/import/sync-commit",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({rows,mode,reason})});
      $("sdmImportSummary").textContent='تم الاعتماد — إضافة: '+result.created+' | تحديث: '+result.updated+' | دون تغيير: '+result.unchanged;
      $("sdmImportCommit").disabled=true;importPreview=null;
    }catch(x){$("sdmImportSummary").textContent=x.message;$("sdmImportSummary").className="message error";}
  };

  const originalStudentSubmit = $("studentForm")?.onsubmit;
  if (originalStudentSubmit) {
    $("studentForm").onsubmit = async event => {
      event.preventDefault();
      const f=event.currentTarget, number=f.elements.university_number.value.trim(), name=f.elements.full_name.value.trim();
      try {
        const p=new URLSearchParams({university_number:number,full_name:name});
        const result=await api("/api/student-duplicates/check?"+p);
        if(result.has_possible_duplicates) {
          const details=result.matches.map(x=>x.university_number+" — "+x.full_name+" ("+x.match_reason+")").join("\\n");
          if(!confirm("تنبيه: توجد سجلات قد تخص الطالب نفسه:\\n"+details+"\\n\\nهل راجعت البيانات وتريد الاستمرار؟")) return;
        }
        await originalStudentSubmit.call(f,event);
      } catch(err) { message("studentMessage",err.message,true); }
    };
  }

  names.studentDataManagement = "إدارة وتحديث البيانات";
  button.onclick = () => { showView("studentDataManagement"); loadDepartments().catch(e=>msg(e.message,true)); };

})();