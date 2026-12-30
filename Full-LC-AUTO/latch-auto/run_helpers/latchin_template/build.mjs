import fs from 'node:fs/promises';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { Workbook, SpreadsheetFile, FileBlob } from '@oai/artifact-tool';

const here = path.dirname(fileURLToPath(import.meta.url));
const root = path.resolve(here, '../..');
const verticals=['ICE BAGGY','BLACK BAGGY','BEIGE BAGGY','BLACK STRAIGHT','WHITE STRAIGHT','WHITE BAGGY','GREY BAGGY'];
const wb = Workbook.create({ defaultFont: 'Helvetica Neue' });
if (process.argv.includes('--help')) {
  console.log(wb.help('table', {search:'columnNames|header|rename',include:'index,examples,notes',maxChars:5000}).ndjson);
  process.exit(0);
}
const fields = JSON.parse(await fs.readFile(path.join(root, 'latchin_field_schema.json'), 'utf8'));
const outputDir = root;
await fs.mkdir(outputDir, { recursive:true });
if (process.argv.includes('--field-defaults')) {
  const target=path.join(root,'Latchin-input-template.xlsx');
  const edited=await SpreadsheetFile.importXlsx(await FileBlob.load(target));
  const sheet=edited.worksheets.getItem('Latchin Inputs');
  const before=sheet.getRange('A1:Z101').values;
  const headers=before[0].map(v=>String(v||'').replace(/ \*$/,''));
  const defaults={'Procurement type':'Express','Shipping provider':'Flipkart','Tax Code':'GST_APPAREL',
    'Country Of Origin':'India','Packer Details':'Made In India','Manufacturer Details':'Made In India'};
  const columns=Object.fromEntries(Object.keys(defaults).map(label=>[label,headers.indexOf(label)]));
  if(Object.values(columns).some(column=>column<0))throw new Error('A requested input column is missing.');
  let count=0;
  for(let row=1;row<before.length;row++) {
    if(!before[row][0])continue;
    for(const [label,value] of Object.entries(defaults))sheet.getCell(row,columns[label]).values=[[value]];
    count++;
  }
  const options=edited.worksheets.getItem('Options');
  const optionValues=options.getRange('A1:G248').values;
  const procurement=optionValues[0].indexOf('Procurement type');
  if(procurement<0)throw new Error('Procurement dropdown source was not found.');
  for(let row=1;row<optionValues.length;row++)
    if(String(optionValues[row][procurement]||'').toLowerCase()==='express')options.getCell(row,procurement).values=[['Express']];
  edited.recalculate();
  await (await SpreadsheetFile.exportXlsx(edited)).save(target);
  const saved=await SpreadsheetFile.importXlsx(await FileBlob.load(target));
  const after=saved.worksheets.getItem('Latchin Inputs').getRange('A1:Z101').values;
  for(let row=0;row<before.length;row++)for(let column=0;column<before[row].length;column++) {
    const changed=row>0&&before[row][0]&&Object.hasOwn(defaults,headers[column]);
    const expected=changed?defaults[headers[column]]:before[row][column];
    if(JSON.stringify(after[row][column])!==JSON.stringify(expected))throw new Error(`Unexpected cell change at ${row+1}, ${column+1}`);
  }
  for(const [sheetName,range,filename] of [
    ['Latchin Inputs','H1:L7','corrected-dropdowns-preview.png'],
    ['Latchin Inputs','V1:Z7','corrected-details-preview.png'],
    ['Options','A1:G5','corrected-options-preview.png'],
  ]) {
    const preview=await edited.render({sheetName,range,scale:1.3,format:'png'});
    await fs.writeFile(path.join(here,filename),new Uint8Array(await preview.arrayBuffer()));
  }
  console.log(`Updated six field defaults in all ${count} input rows and corrected the Express dropdown label.`);
  process.exit(0);
}
if (process.argv.includes('--selling-prices')) {
  const prices=JSON.parse(await fs.readFile(path.join(here,'selling_prices.json'),'utf8'));
  const target=path.join(outputDir,'Latchin-input-template.xlsx');
  const edited=await SpreadsheetFile.importXlsx(await FileBlob.load(target));
  const sheet=edited.worksheets.getItem('Latchin Inputs');
  const before=sheet.getRange('A1:Z101').values;
  const priceColumn=before[0].findIndex(label=>String(label).replace(/ \*$/,'')==='Your selling price');
  if(priceColumn<0) throw new Error('Selling price column not found.');
  const normal=value=>String(value||'').trim().toUpperCase().replace(/\s+/g,' ');
  const normalizedPrices=Object.fromEntries(Object.entries(prices).map(([vertical,price])=>[normal(vertical),price]));
  let count=0;
  for(let row=1;row<before.length;row++) {
    const vertical=normal(before[row][0]);
    if(!Object.hasOwn(normalizedPrices,vertical)) continue;
    const price=normalizedPrices[vertical];
    if(typeof price!=='number'||!Number.isFinite(price)||price<=0) throw new Error(`Invalid selling price for ${vertical}.`);
    sheet.getCell(row,priceColumn).values=[[price]];
    count++;
  }
  edited.recalculate();
  await (await SpreadsheetFile.exportXlsx(edited)).save(target);
  const saved=await SpreadsheetFile.importXlsx(await FileBlob.load(target));
  const after=saved.worksheets.getItem('Latchin Inputs').getRange('A1:Z101').values;
  for(let row=0;row<before.length;row++) for(let column=0;column<before[row].length;column++) {
    const priceChanged=row>0&&column===priceColumn&&Object.hasOwn(normalizedPrices,normal(before[row][0]));
    const expected=priceChanged?normalizedPrices[normal(before[row][0])]:before[row][column];
    if(JSON.stringify(after[row][column])!==JSON.stringify(expected))
      throw new Error(`Unexpected saved value change at row ${row+1}, column ${column+1}.`);
  }
  const preview=await edited.render({sheetName:'Latchin Inputs',range:'A1:H12',scale:1.3,format:'png'});
  await fs.writeFile(path.join(here,'selling-prices-preview.png'),new Uint8Array(await preview.arrayBuffer()));
  console.log(`Updated selling prices in ${count} rows; all other input cells preserved.`);
  process.exit(0);
}
if (process.argv.includes('--fill-existing')) {
  const records=JSON.parse(await fs.readFile(path.join(here,'source_inputs.json'),'utf8'));
  const kinds={
    'ICE BAGGY':'ICE','BLACK BAGGY':'Black-baggy','BEIGE BAGGY':'BEIGE',
    'BLACK STRAIGHT':'Black-Narrow','WHITE STRAIGHT':'White-Narrow',
    'WHITE BAGGY':'White-Baggy','GREY BAGGY':'Grey-Baggy',
  };
  const target=path.join(outputDir,'Latchin-input-template.xlsx');
  const edited=await SpreadsheetFile.importXlsx(await FileBlob.load(target));
  const inputSheet=edited.worksheets.getItem('Latchin Inputs');
  const guideSheet=edited.worksheets.getItem('Guide');
  const prior=inputSheet.getRange('A1:Z101').values;
  const headings=prior[0].map(v=>String(v||'').replace(/ \*$/,''));
  if(headings[0]!=='Vertical'||headings[1]!=='Size') throw new Error('Expected Vertical and Size columns.');
  let count=0;
  for(let i=1;i<prior.length;i++) {
    const [vertical,rawSize]=prior[i];
    if(!vertical) continue;
    const size=String(rawSize), sourceSize=size==='36'?'34':size;
    const matches=records.filter(r=>r.kind===kinds[vertical]&&String(r.size)===sourceSize);
    if(matches.length!==1) throw new Error(`Expected one source row for ${vertical}, size ${sourceSize}; found ${matches.length}.`);
    const source=matches[0];
    const values=headings.slice(2).map(label=>{
      const key=label==='Your selling price'?'Your selling price - flipkart':label;
      let value=source[key]??null;
      if(label==='HSN'&&value!==null) value=String(value);
      if(size==='36'&&label==='Listing Status') value='Inactive';
      if(size==='36'&&label==='Seller SKU ID') {
        if(!String(value).startsWith('FB-34-')) throw new Error(`Unexpected size-34 SKU format: ${value}`);
        value=String(value).replace(/^FB-34-/,'FB-36-');
      }
      return value;
    });
    inputSheet.getRange(`C${i+1}:Z${i+1}`).values=[values];
    count++;
  }
  guideSheet.getRange('B8').values=[['The base SKU stays in Excel. Filling appends 7 characters containing letters and digits.']];
  guideSheet.getRange('B40').values=[['Source: Price-Stock-Shipping-inputs.xlsx, Product Inputs sheet.']];
  guideSheet.getRange('B41').values=[['Size 36 copies size 34, uses a size-36 base SKU, and has Inactive listing status.']];
  guideSheet.getRange('B42').values=[['BLACK STRAIGHT and WHITE STRAIGHT use the matching NARROW source rows.']];
  guideSheet.getRange('B40:E42').format.font={name:'Helvetica Neue',size:10,color:'#1F2937'};
  guideSheet.getRange('B40:E42').format.rowHeight=24;
  inputSheet.getRange('C1:C101').format.columnWidth=50;
  for(let i=0;i<fields.length;i++) {
    if(fields[i].control_type==='number') inputSheet.getRangeByIndexes(1,i+2,100,1).setNumberFormat('General');
  }
  edited.recalculate();
  await (await SpreadsheetFile.exportXlsx(edited)).save(target);
  const checked=await SpreadsheetFile.importXlsx(await FileBlob.load(target));
  if(checked.worksheets.getItem('Latchin Inputs').getRange('C2').values[0][0]!==records.find(r=>r.kind==='ICE'&&String(r.size)==='28')['Seller SKU ID'])
    throw new Error('Saved source SKU verification failed.');
  for(const [sheetName,range,filename] of [
    ['Latchin Inputs','A1:H7','filled-inputs-preview.png'],
    ['Latchin Inputs','P1:Z7','filled-details-preview.png'],
    ['Guide','A35:F43','filled-guide-preview.png'],
  ]) {
    const preview=await edited.render({sheetName,range,scale:1.3,format:'png'});
    await fs.writeFile(path.join(here,filename),new Uint8Array(await preview.arrayBuffer()));
  }
  console.log(`Filled ${count} vertical/size rows; all seven size-36 rows are Inactive.`);
  process.exit(0);
}
if (process.argv.includes('--verticals')) {
  const target=path.join(outputDir,'Latchin-input-template.xlsx');
  const edited=await SpreadsheetFile.importXlsx(await FileBlob.load(target));
  const inputSheet=edited.worksheets.getItem('Latchin Inputs');
  const guideSheet=edited.worksheets.getItem('Guide');
  const prior=inputSheet.getRange('A1:Z101').values;
  if(prior[0][0]==='FSN' && prior.slice(1).some(row=>row.slice(2).some(v=>v!==null&&v!=='')))
    throw new Error('Existing FSN rows contain field values. Assign a vertical to them before migration.');
  const sizes=[...new Set(prior.slice(1).filter(row=>row[1]!==null&&row[1]!=='').map(row=>String(row[1])))];
  const existing=new Map(prior.slice(1).map(row=>[`${row[0]}\n${row[1]}`,row.slice(2)]));
  const rows=verticals.flatMap(vertical=>sizes.map(size=>[vertical,size,...(existing.get(`${vertical}\n${size}`)||Array(24).fill(null))]));
  const oldTable=inputSheet.tables.getItem('LatchinInputRows');
  const tableState={address:oldTable.address,name:oldTable.name,style:oldTable.style,
    showFilterButton:oldTable.showFilterButton,showBandedRows:oldTable.showBandedRows,
    showBandedColumns:oldTable.showBandedColumns,highlightFirstColumn:oldTable.highlightFirstColumn,
    highlightLastColumn:oldTable.highlightLastColumn};
  oldTable.delete();
  inputSheet.getRange('A1').values=[['Vertical']];
  inputSheet.getRange('A2:Z101').clear({applyTo:'contents'});
  inputSheet.getRange(`A2:Z${rows.length+1}`).values=rows;
  const updatedTable=inputSheet.tables.add(tableState.address,true,tableState.name);
  for(const key of ['style','showFilterButton','showBandedRows','showBandedColumns','highlightFirstColumn','highlightLastColumn'])
    updatedTable[key]=tableState[key];
  guideSheet.getRange('B5').values=[['Fill one row per Vertical and Brand Size on Latchin Inputs.']];
  guideSheet.getRange('B10').values=[['Use the queue workbook for FSN and Vertical. Match these inputs by Vertical and Size.']];
  edited.recalculate();
  await (await SpreadsheetFile.exportXlsx(edited)).save(target);
  const reopened=await SpreadsheetFile.importXlsx(await FileBlob.load(target));
  if(reopened.worksheets.getItem('Latchin Inputs').getRange('A1').values[0][0]!=='Vertical')
    throw new Error('Saved Vertical header is missing.');
  for(const [sheetName,range,filename] of [
    ['Latchin Inputs','A1:F12','vertical-inputs-preview.png'],
    ['Guide','A1:F13','vertical-guide-preview.png'],
  ]) {
    const preview=await edited.render({sheetName,range,scale:1.3,format:'png'});
    await fs.writeFile(path.join(here,filename),new Uint8Array(await preview.arrayBuffer()));
  }
  console.log(`Saved ${rows.length} rows for ${verticals.length} verticals and sizes ${sizes.join(', ')}.`);
  process.exit(0);
}
if (process.argv.includes('--update-manufacturer')) {
  // Update the delivered workbook in place, preserving any rows already filled.
  const target=path.join(outputDir,'Latchin-input-template.xlsx');
  const edited=await SpreadsheetFile.importXlsx(await FileBlob.load(target));
  const inputSheet=edited.worksheets.getItem('Latchin Inputs');
  const guideSheet=edited.worksheets.getItem('Guide');
  const before=inputSheet.getRange('A2:Z101').values;
  const oldTable=inputSheet.tables.getItem('LatchinInputRows');
  const tableState={address:oldTable.address,name:oldTable.name,style:oldTable.style,
    showFilterButton:oldTable.showFilterButton,showBandedRows:oldTable.showBandedRows,
    showBandedColumns:oldTable.showBandedColumns,highlightFirstColumn:oldTable.highlightFirstColumn,
    highlightLastColumn:oldTable.highlightLastColumn};
  // The library does not sync table metadata when a header cell is renamed.
  // Recreate the same table over the same cells so Excel's column name matches.
  oldTable.delete();
  inputSheet.getRange('X1').values=[['Manufacturer Details *']];
  const updatedTable=inputSheet.tables.add(tableState.address,true,tableState.name);
  for(const key of ['style','showFilterButton','showBandedRows','showBandedColumns','highlightFirstColumn','highlightLastColumn'])
    updatedTable[key]=tableState[key];
  guideSheet.getRange('D36').values=[['Yes']];
  guideSheet.getRange('B11').values=[['Manufacturer and Packer are filled. Importer is skipped if India hides it.']];
  edited.recalculate();
  await (await SpreadsheetFile.exportXlsx(edited)).save(target);
  const checked=await SpreadsheetFile.importXlsx(await FileBlob.load(target));
  if(JSON.stringify(checked.worksheets.getItem('Latchin Inputs').getRange('A2:Z101').values)!==JSON.stringify(before))
    throw new Error('Existing input values changed during the template update.');
  for(const [sheetName,range,filename] of [
    ['Latchin Inputs','W1:Z6','manufacturer-inputs-preview.png'],
    ['Guide','A30:F39','manufacturer-guide-preview.png'],
  ]) {
    const preview=await edited.render({sheetName,range,scale:1.3,format:'png'});
    await fs.writeFile(path.join(here,filename),new Uint8Array(await preview.arrayBuffer()));
  }
  console.log('Enabled Manufacturer Details and corrected Importer guidance; existing input values preserved.');
  process.exit(0);
}
const inputs = wb.worksheets.add('Latchin Inputs');
const guide = wb.worksheets.add('Guide');
const choices = wb.worksheets.add('Options');
const col = n => { let s=''; for(n++;n>0;n=Math.floor((n-1)/26))s=String.fromCharCode(65+(n-1)%26)+s;return s; };
const headers = ['Vertical', 'Size', ...fields.map(f => f.label + (f.required ? ' *' : ''))];
inputs.getRange('A1:Z1').values = [headers];
inputs.getRange('A2:B36').values = verticals.flatMap(vertical=>['28','30','32','34','36'].map(size => [vertical,size]));
inputs.getRange('A1:Z101').format.font = {name:'Helvetica Neue',size:10,color:'#1F2937'};
inputs.getRange('A1:Z101').format.columnWidth = 20;
inputs.getRange('A1:Z101').format.rowHeight = 22;
inputs.getRange('A1:Z1').format = {fill:'#E5E7EB',font:{bold:true,size:10},wrapText:true,horizontalAlignment:'center',verticalAlignment:'center',rowHeight:44};
inputs.getRange('A2:C101').setNumberFormat('@');
inputs.getRange('T2:T101').setNumberFormat('@');
inputs.getRange('A1:A101').format.columnWidth = 24;
inputs.getRange('B1:B101').format.columnWidth = 10;
inputs.getRange('C1:C101').format.columnWidth = 50;
inputs.getRange('X1:Z101').format.columnWidth = 34;
inputs.freezePanes.freezeRows(1);
inputs.freezePanes.freezeColumns(2);
const table = inputs.tables.add('A1:Z101',true,'LatchinInputRows');
table.showFilterButton = true;

let optionCol=0;
for (let i=0;i<fields.length;i++) {
  const f = fields[i], letter=col(i+2);
  if (f.control_type === 'number') {
    inputs.getRange(`${letter}2:${letter}101`).setNumberFormat('0.########');
    inputs.getRange(`${letter}2:${letter}101`).format.horizontalAlignment = 'right';
    inputs.getRange(`${letter}2:${letter}101`).dataValidation = {rule:{type:'decimal',operator:'greaterThanOrEqual',formula1:Number(f.min || 0)}};
  }
  if (f.control_type === 'select') {
    const labels = f.options.filter(o=>!o.placeholder&&!o.disabled).map(o=>o.label);
    const c=col(optionCol++);
    choices.getRange(`${c}1`).values=[[f.label]];
    choices.getRange(`${c}2:${c}${labels.length+1}`).values=labels.map(label=>[label]);
    // Excel evaluates a quoted sheet range through INDIRECT in list validation.
    inputs.getRange(`${letter}2:${letter}101`).dataValidation = {rule:{type:'list',formula1:`INDIRECT("'Options'!$${c}$2:$${c}$${labels.length+1}")`}};
  }
}
choices.getRange('A1:G248').format.font={name:'Helvetica Neue',size:10,color:'#1F2937'};
choices.getRange('A1:G248').format.columnWidth=28;
choices.getRange('A1:G248').format.rowHeight=18;
choices.getRange('A1:G1').format={fill:'#E5E7EB',font:{bold:true,size:10},rowHeight:32,wrapText:true,horizontalAlignment:'center'};
choices.freezePanes.freezeRows(1);

guide.showGridLines=false;
guide.getRange('A1:F40').format.font={name:'Helvetica Neue',size:10,color:'#1F2937'};
guide.getRange('A1:A40').format.columnWidth=2;
guide.getRange('B1:B40').format.columnWidth=35;
guide.getRange('C1:C40').format.columnWidth=23;
guide.getRange('D1:D40').format.columnWidth=15;
guide.getRange('E1:E40').format.columnWidth=20;
guide.getRange('B2').values=[['Latch-on inputs']];
guide.getRange('B2').format.font={size:14,bold:true};
guide.getRange('B2:E2').format.borders={bottom:{style:'thin',color:'#D1D5DB'}};
guide.getRange('B3').values=[['Guide']];
const instructions=[
  'Fill one row per Vertical and Brand Size on Latchin Inputs.',
  'Columns marked * are required. Leave optional cells blank to keep the current form value.',
  'Use dropdown labels. Enter numeric amounts without currency symbols or units.',
  'The base SKU stays in Excel. Filling appends 7 characters containing letters and digits.',
  'Keep identifiers such as HSN as text. Enter a luxury cess of 5 for 5%.',
  'Use the queue workbook for FSN and Vertical. Match these inputs by Vertical and Size.',
  'Manufacturer and Packer are filled. Importer is skipped if India hides it.',
  'Submit and Close are separate form buttons. The script does not click either.',
];
guide.getRange('B5:B12').values=instructions.map(v=>[v]);
guide.getRange('B5:E12').format.rowHeight=24;
guide.getRange('B14:E14').values=[['Field','Control','Required','Unit']];
guide.getRange('B14:E14').format={fill:'#E5E7EB',font:{bold:true},horizontalAlignment:'center',rowHeight:24};
guide.getRange('B15:E38').values=fields.map(f=>[f.label,f.control_type,f.automation==='skip'?'Skipped':f.required?'Yes':'No',f.unit]);
guide.getRange('B15:E38').format.rowHeight=20;
guide.getRange('A14').values=[['x']];
guide.getRange('A14').format.font.color='#D1D5DB';
// Reserve wide instruction cells without changing the input table's column widths.
guide.getRange('B5:E12').format.wrapText=false;
wb.recalculate();
const xlsx=await SpreadsheetFile.exportXlsx(wb);
const target=path.join(outputDir,'Latchin-input-template.xlsx');
await xlsx.save(target);
const reopened=await SpreadsheetFile.importXlsx(await FileBlob.load(target));
console.log((await reopened.inspect({kind:'table',range:'Latchin Inputs!A1:F6',include:'values',tableMaxRows:6,tableMaxCols:6,maxChars:2000})).ndjson);
for(const [sheetName,range,filename] of [
 ['Latchin Inputs','A1:H7','inputs-preview.png'],
 ['Guide','A1:F39','guide-preview.png'],
 ['Options','A1:G8','options-preview.png'],
]) {
 const preview=await wb.render({sheetName,range,scale:1.3,format:'png'});
 await fs.writeFile(path.join(here,filename),new Uint8Array(await preview.arrayBuffer()));
}
console.log(target);
