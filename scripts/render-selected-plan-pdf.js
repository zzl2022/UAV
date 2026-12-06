// Server fallback for an interactive export when a desktop office converter fails.
// Reuse the same document definition and bundled Chinese font as the original panel.
import {readFile,writeFile} from 'node:fs/promises';
import pdfMake from 'pdfmake/build/pdfmake.js';
import {createDeploymentDocument,createDeploymentDocumentAll} from '../src/task3/deployment-doc.js';
import {buildBriefDocument,buildDocument} from '../src/task3/deployment-pdf.js';

const chunks=[];
for await(const chunk of process.stdin)chunks.push(chunk);
const request=JSON.parse(Buffer.concat(chunks).toString('utf8'));
const {report,run,activePlanId,conditionId,sceneName}=request;
const {book,previousInputs,daily,deviceViews,selection}=request.review;
const review={book,previousInputs,daily,sceneName,deviceViews:{[activePlanId]:deviceViews[activePlanId]},selection};
const args={report,run,activePlanId,conditionId,review};
const definition=request.kind==='brief'
 ?buildBriefDocument(createDeploymentDocument(args))
 :buildDocument(createDeploymentDocumentAll(args).plans);
const filename='NotoSansSC-Regular.otf';
const font=await readFile(new URL('../public/fonts/'+filename,import.meta.url));
pdfMake.sharedVirtualfs.writeFileSync(filename,font.toString('base64'),'base64');
pdfMake.fonts={NotoSansSC:{normal:filename,bold:filename,italics:filename,bolditalics:filename}};
await writeFile(process.argv[2],await pdfMake.createPdf(definition).getBuffer());
