import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import * as path from "node:path";
import test from "node:test";

import { renderOrdinaryForm } from "../src/ordinaryFormPreviewModel";

test("renders saved positions, tabs, table headings and packaged pictures without executing form content", async () => {
  const calls: string[] = [];
  const html = await renderOrdinaryForm(`<Form ordinaryFormVersion="2.1">
    <Width>320</Width><Caption>&lt;script&gt;data&lt;/script&gt;</Caption><ChildItems>
      <Panel name="Pages"><Position><Left>12</Left><Top>4</Top><Width>240</Width><Height>90</Height></Position>
       <ChildItems><Page name="First"><Title>Основное</Title><ChildItems>
         <Table name="Rows"><Columns><Column name="Total"><Header><DefaultText>Сумма</DefaultText></Header></Column></Columns></Table>
       </ChildItems></Page><Page name="Second"><Title>Вторая вкладка</Title></Page></ChildItems>
      </Panel>
      <PictureDecoration name="Logo"><Picture resourceUri="Form/Resources/icon.png"/></PictureDecoration>
      <PictureDecoration name="Refresh"><Picture standardName="Refresh"/></PictureDecoration>
      <LabelDecoration name="Styled">
        <BackColor kind="absolute" red="12" green="34" blue="56" alpha="255"/>
        <TextColor kind="styleReference" styleName="StyleColors.FormTextColor"/>
        <Font kind="absolute" faceName="Arial" height="9" bold="true"/>
      </LabelDecoration>
      <Button name="Hidden"><Visible>false</Visible></Button>
    </ChildItems></Form>`, async (resource) => {
    calls.push(resource);
    return { mime: "image/png", bytes: Buffer.from([1, 2, 3]) };
  }, async (name) => {
    assert.equal(name, "Refresh");
    return { mime: "image/png", bytes: Buffer.from([4, 5, 6]) };
  });
  assert.match(html, /width:320px/);
  assert.match(html, /left:12px;top:4px;width:240px;height:90px/);
  assert.match(html, /type="radio".*Основное/);
  assert.match(html, /type="radio".*Вторая вкладка/);
  assert.match(html, /<th[^>]*>Сумма<\/th>/);
  assert.match(html, /src="data:image\/png;base64,AQID"/);
  assert.match(html, /src="data:image\/png;base64,BAUG"/);
  assert.match(html, /background:rgba\(12,34,56,1\);color:var\(--form-ink\);font-family:&#39;Arial&#39;,sans-serif;font-size:9pt;font-weight:bold/);
  assert.match(html, /&lt;script&gt;data&lt;\/script&gt;/);
  assert.doesNotMatch(html, /<script|Hidden/);
  assert.deepEqual(calls, ["Form/Resources/icon.png"]);
});

test("rejects managed forms and XML with a document type", async () => {
  for (const xml of [
    '<Form xmlns="http://v8.1c.ru/8.3/xcf/logform"/>',
    '<!DOCTYPE Form [<!ENTITY caption "example">]><Form ordinaryFormVersion="2.1">&caption;</Form>',
  ]) {
    await assert.rejects(renderOrdinaryForm(xml, async () => undefined), /XML обычной формы/);
  }
});

test("embeds native standard PNG and SVG pictures by their identifiers", async () => {
  const directory = path.resolve(__dirname, "../../media/ordinary-form");
  const pictures = new Map([
    ["Delete", { extension: "png", mime: "image/png" }],
    ["Attach", { extension: "svg", mime: "image/svg+xml" }],
  ]);
  const html = await renderOrdinaryForm(`<Form ordinaryFormVersion="2.1"><ChildItems>
    <PictureDecoration name="Delete"><Picture standardName="Delete"/></PictureDecoration>
    <PictureDecoration name="Attach"><Picture standardName="Attach"/></PictureDecoration>
  </ChildItems></Form>`, async () => undefined, async (name) => {
    const format = pictures.get(name)!;
    return { mime: format.mime, bytes: await readFile(path.join(directory, `${name}.${format.extension}`)) };
  });
  assert.match(html, /data:image\/png;base64,iVBORw0KGgo/);
  assert.match(html, /data:image\/svg\+xml;base64,PD94bWw/);
});
