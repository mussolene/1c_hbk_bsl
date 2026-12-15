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

test("renders root pages and resolves picture IDs exported by oof", async () => {
  const pictures: [string, boolean | undefined][] = [];
  const html = await renderOrdinaryForm(`<Form ordinaryFormVersion="2.1">
    <CaptionPicture>100</CaptionPicture>
    <PictureAssets>
      <PictureAsset id="100" relativePath="CaptionPicture.png"/>
      <PictureAsset id="200" relativePath="Items/Delete/Picture.png"/>
    </PictureAssets>
    <ChildItems><Page name="Первая"><ChildItems>
      <Panel name="Вложенная"><ShowTabs member="DontUse"/><ChildItems>
        <Page name="ПоУмолчанию"/><Page name="Текущая"><IsOpen>true</IsOpen><ChildItems>
          <Button name="Удалить"><Picture>200</Picture></Button>
        </ChildItems></Page>
      </ChildItems></Panel>
    </ChildItems></Page><Page name="Вторая"><IsOpen>true</IsOpen><ChildItems>
      <LabelDecoration name="Данные"><Position><Left>12</Left><Top>8</Top></Position></LabelDecoration>
    </ChildItems></Page></ChildItems>
  </Form>`, async (resource, packageRelative) => {
    pictures.push([resource, packageRelative]);
    return { mime: "image/png", bytes: Buffer.from([1, 2, 3]) };
  });
  assert.deepEqual(pictures, [["CaptionPicture.png", true], ["Items/Delete/Picture.png", true]]);
  assert.match(html, /id="tab-\d+-1" checked><label[^>]*>Вторая/);
  assert.match(html, /class="page"><div class="control label" style="left:12px;top:8px;[^"]*">Данные/);
  assert.match(html, /aria-label="Удалить"[^>]*><img[^>]*><span><\/span>/);
  assert.doesNotMatch(html, /title="Page"|ПоУмолчанию/);
});

test("shows source and build actions only for the corresponding form format", async () => {
  const xml = '<Form ordinaryFormVersion="2.1"/>';
  const noPicture = async () => undefined;
  for (const source of ["bin", "pretty", "xml"] as const) {
    const html = await renderOrdinaryForm(xml, noPicture, undefined, { source, nonce: "unit-test" });
    assert.ok(html.includes('data-action="edit"'));
    assert.equal(html.includes('data-action="xml">Открыть XML</button>'), source === "pretty");
    assert.equal(html.includes('data-action="raw"'), source === "pretty");
    assert.equal(html.includes('data-action="build"'), source === "xml");
    assert.match(html, /script-src 'nonce-unit-test'/);
    assert.match(html, /<script nonce="unit-test">/);
    assert.doesNotMatch(html, /Частичный предпросмотр/);
  }
});

test("allows read-only XML inspection of partial PrettyData without enabling export or build", async () => {
  for (const source of ["bin", "pretty", "xml"] as const) {
    const xml = '<Form ordinaryFormVersion="2.1" reconstructionComplete="false"><ChildItems>' +
      '<Button name="Test"/></ChildItems></Form>';
    const html = await renderOrdinaryForm(xml, async () => undefined, undefined, { source, nonce: "unit-test" });
    assert.match(html, /role="status">Частичный предпросмотр/);
    assert.match(html, /<button[^>]*disabled[^>]*><span>Test<\/span><\/button>/);
    assert.equal(html.includes('data-action="xml">Открыть XML</button>'), source === "pretty");
    assert.equal(html.includes('data-action="raw"'), source === "pretty");
    assert.equal(html.includes('data-action="edit"'), source === "xml");
    assert.doesNotMatch(html, /data-action="build"|Выгрузить XML/);
  }
});

test("uses the form panel and button colors and renders native pictures in their controls", async () => {
  const pictureNames: string[] = [];
  const html = await renderOrdinaryForm(`<Form ordinaryFormVersion="2.1">
    <CaptionPicture standardName="Attach"/>
    <Panel><BackColor kind="styleReference" styleName="WebColors.White"/>
      <FieldBackColor kind="styleReference" styleName="StyleColors.FieldBackColor"/></Panel>
    <ChildItems>
      <Button name="Сохранить"><ButtonBackColor kind="styleReference" styleName="StyleColors.ButtonBackColor"/>
        <ButtonTextColor kind="styleReference" styleName="WebColors.Blue"/>
        <PictureLocation member="Right"/><Picture standardName="SaveFile"/></Button>
      <InputField name="Выбор"><ChoiceButton>true</ChoiceButton><OpenButton>true</OpenButton></InputField>
      <CommandBar name="Панель"><Buttons><CommandBarButton name="Обновить" type="Action">
        <Text>Обновить</Text><Representation>PictureText</Representation><Picture standardName="Refresh"/>
      </CommandBarButton><CommandBarButton name="Восстановить" type="Action">
        <StandardAction command="RestoreValues"/>
      </CommandBarButton></Buttons></CommandBar>
      <SpreadsheetDocumentField name="Отчет"/>
    </ChildItems></Form>`, async () => undefined, async (name) => {
    pictureNames.push(name);
    return { mime: "image/png", bytes: Buffer.from([1, 2, 3]) };
  });
  assert.deepEqual(pictureNames, ["Attach", "SaveFile", "InputFieldSelect", "InputFieldOpen", "Refresh", "RestoreValues"]);
  assert.match(html, /class="form" style="[^"]*background:white"/);
  assert.doesNotMatch(html, /--field-surface:var\(--field-surface\)/);
  assert.match(html, /flex-direction:row-reverse;background:var\(--button-surface\);color:blue/);
  assert.match(html, /class="command" title="Обновить"><img[^>]+>Обновить/);
  assert.match(html, /class="command" title="Восстановить значения"><img[^>]+><\/span>/);
  assert.match(html, /class="document-sheet" role="img" aria-label="Отчет"/);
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
