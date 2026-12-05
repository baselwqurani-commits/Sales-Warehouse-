const $=s=>document.querySelector(s), $$=s=>[...document.querySelectorAll(s)];
let products=[],customers=[],cart=[];
const fmt=n=>Number(n||0).toLocaleString('ar-SA',{minimumFractionDigits:2,maximumFractionDigits:2});
const esc=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
function formatDate(value) {
  if (!value) return '—';
  const d = new Date(value);
  if (isNaN(d)) return value;
  return d.toLocaleDateString('ar-SA-u-ca-gregory');
}
function toast(t){let x=$('#toast');x.textContent=t;x.style.display='block';setTimeout(()=>x.style.display='none',3000)}
async function api(url,opts={}){let r=await fetch(url,{headers:{'Content-Type':'application/json'},...opts});let d=await r.json().catch(()=>({}));if(!r.ok)throw Error(d.error||'حدث خطأ');return d}
function table(rows,cols){if(!rows.length)return '<p class="muted">لا توجد بيانات حتى الآن</p>';return '<table><thead><tr>'+cols.map(c=>'<th>'+c[1]+'</th>').join('')+'</tr></thead><tbody>'+rows.map(r=>'<tr>'+cols.map(c=>'<td>'+c[0](r)+'</td>').join('')+'</tr>').join('')+'</tbody></table>'}
async function refresh(){
 products=await api('/api/products');
 customers=await api('/api/customers');
 const warehouses=await api('/api/warehouses');

  const warehouseOptions='<option value="">اختر موقع التخزين</option>'+warehouses.map(w=>`<option value="${w.id}">${esc(w.name)}</option>`).join('');
  $('#productWarehouse').innerHTML=warehouseOptions;
  $('#invoiceWarehouse').innerHTML=warehouseOptions;
  $('#taxWarehouse').innerHTML=warehouseOptions;
  $('#transferProduct').innerHTML='<option value="">اختر المادة</option>'+products.map(p=>`<option value="${p.id}">${esc(p.name)}</option>`).join('');
  $('#transferFrom').innerHTML=warehouseOptions.replace('اختر موقع التخزين','من مستودع');
  $('#transferTo').innerHTML=warehouseOptions.replace('اختر موقع التخزين','إلى مستودع');

$('#productsTable').innerHTML=table(products,[ [r=>esc(r.code),'الرمز'],[r=>esc(r.name),'المادة'],[r=>r.total_stock,'إجمالي الكمية'],[r=>esc(r.warehouse_stock||'لا يوجد رصيد'),'تفصيل المواقع'],[r=>fmt(r.price),'السعر'],[r=>`<button onclick="addStock(${r.id})">إضافة مخزون</button> <button onclick="editPrice(${r.id},${r.price})">تعديل السعر</button> <button onclick="deleteProduct(${r.id})">حذف</button>`,'إجراء'] ]);
window.addStock=async id=>{
  const p=products.find(x=>x.id===id);
  if(!p)return;
  try{
    const warehouses=await api('/api/warehouses');
    const choice=prompt('اختر موقع التخزين برقم:\n'+warehouses.map(w=>w.id+' - '+w.name).join('\n'));
    if(choice===null)return;
    const warehouse=warehouses.find(w=>w.id===Number(choice));
    if(!warehouse)return toast('رقم الموقع غير صحيح');
    const qty=Number(prompt('أدخل الكمية المراد إضافتها'));
    if(!Number.isInteger(qty)||qty<=0)return toast('أدخل كمية صحيحة أكبر من صفر');
    await api('/api/products/'+id+'/stock',{method:'POST',body:JSON.stringify({warehouse_id:warehouse.id,qty})});
    toast('تمت إضافة المخزون');
    await refresh();
  }catch(e){toast(e.message)}
}; 
  $('#customersTable').innerHTML=table(customers,[[r=>esc(r.name),'الاسم'],[r=>esc(r.phone),'الهاتف'],[r=>r.credit_allowed?'آجل':'نقدي فقط','نوع الحساب'],[r=>fmt(r.opening_balance),'الرصيد الافتتاحي'],[r=>`<button onclick="showStatement(${r.id})">كشف الحساب</button> <button onclick="addPayment(${r.id})">تسجيل دفعة</button> <button onclick="editCustomer(${r.id})">تعديل</button>`,'إجراء']]);
 $('#invoiceCustomer').innerHTML='<option value="">اختر الزبون (للآجل)</option>'+customers.map(c=>`<option value="${c.id}">${esc(c.name)}</option>`).join('');
$('#itemProduct').innerHTML=products.map(p=>`<option value="${p.id}">${esc(p.name)} — إجمالي المخزون ${p.total_stock}</option>`).join('');
 await loadInvoices();
 await dashboard();
}async function dashboard(){let d=await api('/api/dashboard');$('#stats').innerHTML=[['مبيعات اليوم',fmt(d.today_sales)+' ر.س'],['فواتير اليوم',d.today_invoices],['وحدات المخزون',d.stock_units],['ديون الزبائن',fmt(d.customer_debts)+' ر.س']].map(x=>`<div class="stat"><span>${x[0]}</span><strong>${x[1]}</strong></div>`).join('')}
async function loadInvoices(){
  let a=await api('/api/invoices');
  $('#invoicesTable').innerHTML=table(a,[
    [r=>r.id,'رقم السجل الداخلي'],
    [r=>esc(r.number),'رقم الفاتورة'],
    [r=>r.source_type==='tax'?'ضريبية':'عادية','مصدر الفاتورة'],
    [r=>esc(r.customer_name||'—'),'الزبون'],
    [r=>r.kind==='cash'?'نقدية':'آجلة','النوع'],
    [r=>fmt(r.total),'الإجمالي'],
    [r=>esc(r.warehouse_name||'—'),'موقع التخزين'],
    [r=>formatDate(r.created_at),'التاريخ'],
    [r=>`<button onclick="viewInvoice(${r.id})">عرض / طباعة</button>`,'']
  ]);
}
$('#taxUploadForm').onsubmit = async e => {
  e.preventDefault();

  const file = $('#taxPdfFile').files[0];
  if (!file) return toast('اختر ملف PDF');

  const form = new FormData();
  form.append('file', file);

  try {
    const response = await fetch('/api/tax-invoices/upload', {
      method: 'POST',
      body: form
    });

    const data = await response.json();

    if (!response.ok) throw Error(data.error || 'فشل رفع الملف');

    $('#taxUploadResult').innerHTML =
      '<p>تم رفع الملف بنجاح.</p>' +
      `<p>عدد المواد المستخرجة: ${(data.suggested_items || []).length}</p>` +
      '<p>النص المستخرج من الفاتورة:</p>' +
      '<pre style="white-space:pre-wrap">' +
      esc(data.extracted_text) +
      '</pre>';

    await loadTaxInvoices();

    toast('تم رفع الفاتورة');
    e.target.reset();
  } catch (error) {
    toast(error.message);
  }
};
async function loadTaxInvoices() {
  try {
    const rows = await api('/api/tax-invoices');

    $('#taxInvoicesTable').innerHTML = table(rows, [
      [r => r.id, 'رقم السجل'],
      [r => esc(r.file_name), 'اسم الملف'],
      [r => esc(r.invoice_number || 'لم يحدد'), 'رقم الفاتورة'],
      [r => r.status === 'approved' ? 'معتمدة' : 'بانتظار المراجعة', 'الحالة'],
[r => `<a href="/api/tax-invoices/${r.id}/pdf" target="_blank">فتح PDF</a> <button onclick="reviewTaxInvoice(${r.id})">مراجعة</button>`, 'الملف']
    ]);
  } catch (error) {
    toast(error.message);
  }
}
window.reviewTaxInvoice = async id => {
  try {
    const rows = await api('/api/tax-invoices');
    const row = rows.find(x => x.id === id);
    if (!row) return toast('الفاتورة غير موجودة');
        if (!Number($('#taxWarehouse').value)) return toast('اختر موقع إخراج البضاعة أولاً، ثم أعد فتح المراجعة');

    $('#taxReviewId').value = id;
    $('#taxInvoiceNumber').value = row.invoice_number || '';
    $('#taxInvoiceDate').value = row.invoice_date || '';
    $('#taxCustomer').innerHTML =
      '<option value="">اختر الزبون للفاتورة الآجلة</option>' +
      customers.map(c => `<option value="${c.id}">${esc(c.name)}</option>`).join('');

        $('#taxReviewItems').innerHTML = '';

    const suggested = row.suggested_items || [];

        const normalizeName = value => String(value || '')
      .toLowerCase()
      .replace(/[أإآ]/g, 'ا')
      .replace(/ة/g, 'ه')
      .replace(/[ًٌٍَُِّْـ]/g, '')
      .replace(/[^a-z0-9\u0600-\u06FF]/g, '');

    suggested.forEach(item => {
      addTaxReviewItem();

      const reviewRow = $('#taxReviewItems').lastElementChild;

      reviewRow.insertAdjacentHTML(
        'afterbegin',
        `<input class="taxDescription" value="${esc(item.description)}" readonly placeholder="وصف المادة المستخرج">`
      );

      const extractedName = normalizeName(item.description);
            const warehouseId = Number($('#taxWarehouse').value);
      const matched = products.find(p => {
        const stock = p.warehouse_stock?.split(' | ').find(x => x.startsWith(warehouseId + ':'));
        return normalizeName(p.name) === extractedName &&
          stock && Number(stock.split(': ')[1]) > 0;
      });

      const productSelect = reviewRow.querySelector('.taxProduct');
      productSelect.value = matched ? String(matched.id) : '';

      reviewRow.querySelector('.taxQty').value = item.qty;
      reviewRow.querySelector('.taxPrice').value = item.unit_price;

      if (!matched) {
        reviewRow.style.border = '2px solid red';
        reviewRow.title = 'لم يتم العثور على مادة مطابقة؛ اختر المادة الصحيحة';
      }
    });

    $('#taxUploadResult').innerHTML =
      '<h4>النص المستخرج من PDF — راجعه يدوياً</h4>' +
      `<pre style="white-space:pre-wrap">${esc(row.extracted_text)}</pre>` +
      `<p>المواد المقترحة: ${suggested.length}. راجع مطابقة كل مادة مع المخزون.</p>`;    $('#taxReviewItems').dataset.taxId = id;
  } catch (error) {
    toast(error.message);
  }
};

function addTaxReviewItem() {
  const row = document.createElement('div');
  row.className = 'formgrid';
  row.innerHTML = `
    <select class="taxProduct" required>
      <option value="">اختر مادة المخزون</option>
${products.filter(p => {
  const wid=Number($('#taxWarehouse').value);
  if(!wid)return false;
  const stock=p.warehouse_stock?.split(' | ').find(x=>x.startsWith(wid+':'));
  return stock && Number(stock.split(': ')[1])>0;
}).map(p => `<option value="${p.id}">${esc(p.name)}</option>`).join('')}
    </select>
    <input class="taxQty" type="number" min="1" value="1" placeholder="الكمية">
    <input class="taxPrice" type="number" min="0" step=".01" placeholder="سعر الوحدة">
    <button type="button" class="removeTaxItem">حذف</button>
  `;
  row.querySelector('.removeTaxItem').onclick = () => row.remove();
  $('#taxReviewItems').appendChild(row);
}

$('#addTaxItem').onclick = () => {
  if (!products.length) return toast('أضف مواد للمخزون أولاً');
  addTaxReviewItem();
};
$('#taxWarehouse').onchange=()=>{$('#taxReviewItems').innerHTML='';};

$('#taxApproveForm').onsubmit = async e => {
  e.preventDefault();

  if(!Number($('#taxWarehouse').value))return toast('اختر موقع إخراج البضاعة');
  const id = $('#taxReviewId').value;
  const items = [...$('#taxReviewItems').querySelectorAll('.formgrid')].map(row => ({
    product_id: Number(row.querySelector('.taxProduct').value),
    qty: Number(row.querySelector('.taxQty').value),
    unit_price: Number(row.querySelector('.taxPrice').value)
  }));
  if (items.some(item =>
    !item.product_id || !Number.isInteger(item.qty) ||
    item.qty <= 0 || !Number.isFinite(item.unit_price) ||
    item.unit_price < 0
  )) {
    return toast('راجع المواد والكميات والأسعار قبل الاعتماد');
  }
  try {
    const result = await api(`/api/tax-invoices/${id}/approve`, {
      method: 'POST',
      body: JSON.stringify({
        invoice_number: $('#taxInvoiceNumber').value,
        invoice_date: $('#taxInvoiceDate').value,
        payment_kind: $('#taxPaymentKind').value,
        customer_id: $('#taxCustomer').value || null,
warehouse_id: Number($('#taxWarehouse').value),
         items
      })
    });

    toast('تم اعتماد الفاتورة وخصم المخزون');
    e.target.reset();
    $('#taxReviewItems').innerHTML = '';
    await refresh();
    await loadTaxInvoices();
  } catch (error) {
    toast(error.message);
  }
};
$('#productForm').onsubmit=async e=>{e.preventDefault();let f=new FormData(e.target),d=Object.fromEntries(f);try{await api('/api/products',{method:'POST',body:JSON.stringify(d)});e.target.reset();toast('تم حفظ المادة');refresh()}catch(x){toast(x.message)}};
window.editPrice=async(id,p)=>{let x=products.find(a=>a.id===id);let code=prompt('رمز المادة',x.code);if(code===null)return;let name=prompt('اسم المادة',x.name);if(name===null)return;let v=prompt('سعر البيع الجديد',p);if(v===null)return;try{await api('/api/products/'+id,{method:'PUT',body:JSON.stringify({...x,code,name,price:v})});toast('تم تعديل السعر');refresh()}catch(e){toast(e.message)}};
window.deleteProduct=async id=>{if(!confirm('تأكيد حذف المادة؟'))return;try{await api('/api/products/'+id,{method:'DELETE'});toast('تم الحذف');refresh()}catch(e){toast(e.message)}};
$('#customerForm').onsubmit=async e=>{e.preventDefault();let f=new FormData(e.target),d=Object.fromEntries(f);d.credit_allowed=f.has('credit_allowed');try{await api('/api/customers',{method:'POST',body:JSON.stringify(d)});e.target.reset();toast('تم حفظ الزبون');refresh()}catch(x){toast(x.message)}};
window.editCustomer=async id=>{let c=customers.find(x=>x.id===id);let name=prompt('اسم الزبون',c.name);if(name===null)return;let phone=prompt('رقم الهاتف',c.phone||'');if(phone===null)return;let address=prompt('العنوان',c.address||'');if(address===null)return;let credit=confirm('هل تسمح لهذا الزبون بالشراء الآجل؟');try{await api('/api/customers/'+id,{method:'PUT',body:JSON.stringify({name,phone,address,credit_allowed:credit})});toast('تم تعديل بيانات الزبون');refresh()}catch(e){toast(e.message)}};
window.showStatement=async id=>{try{let d=await api('/api/customers/'+id+'/statement');alert('كشف حساب: '+d.customer.name+'\nالرصيد الحالي: '+fmt(d.balance)+'\n\n'+d.rows.map(r=>`${formatDate(r.date)} | ${r.type} | مدين ${fmt(r.debit)} | دائن ${fmt(r.credit)} | الرصيد ${fmt(r.balance)}`).join('\n'))}catch(e){toast(e.message)}};
window.addPayment=async id=>{let amount=prompt('قيمة الدفعة');if(!amount)return;let note=prompt('ملاحظات (اختياري)')||'';try{await api('/api/customers/'+id+'/payments',{method:'POST',body:JSON.stringify({amount,note})});toast('تم تسجيل الدفعة');refresh()}catch(e){toast(e.message)}};
$('#addItem').onclick=()=>{let p=products.find(x=>x.id==$('#itemProduct').value),qty=Number($('#itemQty').value),price=Number($('#itemPrice').value||p?.price),warehouse_id=Number($('#invoiceWarehouse').value);if(!warehouse_id)return toast('اختر موقع إخراج البضاعة أولاً');if(!p||qty<1||!Number.isFinite(price)||price<0)return toast('أدخل بيانات صحيحة');let stock=p.warehouse_stock?.split(' | ').find(x=>x.startsWith(warehouse_id+':'));let available=stock?Number(stock.split(': ')[1]):0;if(qty>available)return toast('الكمية أكبر من المتوفر في هذا الموقع ('+available+')');let old=cart.find(x=>x.product_id===p.id);if(old){if(old.qty+qty>available)return toast('الكمية الإجمالية أكبر من المتوفر في هذا الموقع');old.qty+=qty}else cart.push({product_id:p.id,name:p.name,qty,unit_price:price});renderCart();$('#itemPrice').value=''};
function renderCart(){$('#cart').innerHTML=table(cart,[[r=>esc(r.name),'المادة'],[r=>r.qty,'الكمية'],[r=>fmt(r.unit_price),'سعر الوحدة'],[r=>fmt(r.qty*r.unit_price),'الإجمالي'],[r=>`<button onclick="removeCart(${r.product_id})">إزالة</button>`,'']]);$('#cartTotal').textContent=fmt(cart.reduce((s,x)=>s+x.qty*x.unit_price,0))}
window.removeCart=id=>{cart=cart.filter(x=>x.product_id!==id);renderCart()};
$('#invoiceWarehouse').onchange=()=>{if(cart.length){cart=[];renderCart();toast('تم تغيير الموقع وإفراغ السلة؛ أضف المواد من جديد')}};
$('#invoiceForm').onsubmit=async e=>{
 e.preventDefault();
 if(!cart.length)return toast('أضف مادة واحدة على الأقل');
 let kind=$('[name=kind]').value,cid=$('#invoiceCustomer').value,warehouse_id=Number($('#invoiceWarehouse').value);
 if(!warehouse_id)return toast('اختر موقع إخراج البضاعة');
 try{
  let d=await api('/api/invoices',{method:'POST',body:JSON.stringify({kind,customer_id:cid||null,warehouse_id,items:cart})});
  cart=[];renderCart();toast('تم اعتماد الفاتورة '+d.number);await refresh();viewInvoice(d.id)
 }catch(x){toast(x.message)}
};
window.viewInvoice=async id=>{try{let d=await api('/api/invoices/'+id),i=d.invoice;let w=window.open('','_blank');w.document.write(`<html lang="ar" dir="rtl"><meta charset="utf-8"><title>فاتورة ${i.number}</title><body style="font-family:Tahoma;padding:30px"><h2>${i.source_type === 'tax' ? 'فاتورة ضريبية — بيانات مستخرجة من الأصل' : 'فاتورة مبيعات'}</h2><p>رقم: ${i.number}</p><p>التاريخ: ${formatDate(i.created_at)}</p><p>الزبون: ${i.customer_name||'نقدي'}</p><p>موقع التخزين: ${i.warehouse_name||'غير محدد'}</p><table border="1" cellpadding="8" width="100%"><tr><th>المادة</th><th>الكمية</th><th>سعر الوحدة</th><th>الإجمالي</th></tr>${d.items.map(x=>`<tr><td>${x.product_name}</td><td>${x.qty}</td><td>${fmt(x.unit_price)}</td><td>${fmt(x.line_total)}</td></tr>`).join('')}</table><h3>الإجمالي: ${fmt(i.total)}</h3>${i.source_type === 'tax' ? '<p>هذه نسخة داخلية من بيانات الفاتورة الضريبية، والأصل محفوظ بصيغة PDF.</p>' : '<p>لا تشمل هذه الفاتورة ضريبة.</p>'}<button onclick="print()">طباعة / حفظ PDF</button></body></html>`);w.document.close()}catch(e){toast(e.message)}};
$('#loadReturn').onclick=async()=>{let id=$('#returnInvoiceId').value;try{let d=await api('/api/invoices/'+id);$('#returnLines').innerHTML=d.items.map(x=>`<div class="formgrid"><span>${esc(x.product_name)} (مباع ${x.qty})</span><input type="number" min="0" max="${x.qty}" value="0" id="ret-${x.id}"><input type="hidden" value="${x.id}"></div>`).join('')+`<button onclick="submitReturn(${id})">اعتماد المرتجع</button>`;$('#returnLines').dataset.items=JSON.stringify(d.items)}catch(e){toast(e.message)}};
window.submitReturn=async id=>{let items=JSON.parse($('#returnLines').dataset.items||'[]').map(x=>({invoice_item_id:x.id,qty:Number($('#ret-'+x.id).value)})).filter(x=>x.qty>0);try{let d=await api('/api/invoices/'+id+'/returns',{method:'POST',body:JSON.stringify({items})});toast('تم تسجيل المرتجع: '+fmt(d.total));refresh()}catch(e){toast(e.message)}};
$('#transferForm').onsubmit=async e=>{
  e.preventDefault();
  const product_id=Number($('#transferProduct').value);
  const from_warehouse_id=Number($('#transferFrom').value);
  const to_warehouse_id=Number($('#transferTo').value);
  const qty=Number($('#transferQty').value);

  if(!product_id||!from_warehouse_id||!to_warehouse_id||!Number.isInteger(qty)||qty<=0)
    return toast('أكمل البيانات وأدخل كمية صحيحة');
  if(from_warehouse_id===to_warehouse_id)
    return toast('اختر مستودعين مختلفين');

  try{
    await api('/api/stock-transfers',{
      method:'POST',
      body:JSON.stringify({product_id,from_warehouse_id,to_warehouse_id,qty})
    });
    e.target.reset();
    toast('تم تحويل المخزون');
    await refresh();
  }catch(error){
    toast(error.message);
  }
};
$('#runReport').onclick=async()=>{
  try {
    let d=await api('/api/reports?from='+$('#fromDate').value+'&to='+$('#toDate').value);

    $('#reportOutput').innerHTML =
      `<div class="cards">
        <div class="stat">إجمالي المبيعات<strong>${fmt(d.sales)}</strong></div>
        <div class="stat">الفواتير العادية<strong>${fmt(d.regular_sales)}</strong></div>
        <div class="stat">الفواتير الضريبية<strong>${fmt(d.tax_sales)}</strong></div>
        <div class="stat">نقدي<strong>${fmt(d.cash)}</strong></div>
        <div class="stat">آجل<strong>${fmt(d.credit)}</strong></div>
      </div>
      <h4>أرصدة الزبائن</h4>` +
      table(d.debts,[[r=>esc(r.name),'الزبون'],[r=>fmt(r.balance),'الرصيد']]) +
      '<h4>المخزون الحالي</h4>' +
table(d.products,[[r=>esc(r.code),'الرمز'],[r=>esc(r.name),'المادة'],[r=>r.total_stock,'إجمالي الكمية'],[r=>esc(r.warehouse_stock||'لا يوجد رصيد'),'تفصيل المواقع'],[r=>fmt(r.price),'السعر']]);

    let s=await api('/api/stock');
    $('#stockTable').innerHTML=table(s,[[r=>esc(r.product_name),'المادة'],[r=>esc(r.warehouse_name||'—'),'موقع التخزين'],[r=>r.qty_change,'التغير'],[r=>esc(r.reason),'السبب'],[r=>esc(r.ref),'المرجع'],[r=>formatDate(r.created_at),'التاريخ']]);
  } catch(e) {
    toast(e.message);
  }
};
$$('nav button').forEach(b=>b.onclick=()=>{$$('nav button').forEach(x=>x.classList.remove('active'));b.classList.add('active');$$('.page').forEach(x=>x.classList.add('hidden'));$('#'+b.dataset.page).classList.remove('hidden');$('#heading').textContent=b.textContent;if(b.dataset.page==='reports')$('#runReport').click();if(b.dataset.page==='taxInvoices')loadTaxInvoices()});
$('#today').textContent=new Date().toLocaleDateString('ar-SA-u-ca-gregory',{dateStyle:'full'});
refresh().catch(e=>toast(e.message));
