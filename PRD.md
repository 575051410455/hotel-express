# Product Requirement Document (PRD)

**Project Name:** Express ERP Auto-Key (RPA) Integration System  
**Document Version:** 1.0.0  
**Date:** 2026-08-11  

---

## 1. Executive Summary & Project Goals
The **Express ERP Auto-Key (RPA) Integration System** is designed to automate the data entry (Auto-Key) processes of the desktop-based **Express ERP** software. Since Express ERP relies on database indexes and tightly coupled business validation rules that update multiple modules (Accounts Payable, Accounts Receivable, Inventory, Taxes, General Ledger) simultaneously, direct database manipulation (such as writing to `.DBF` files) is highly discouraged. The most reliable and safe approach is executing actions via the user interface (GUI) using an RPA worker driven by Python (`pywinauto` or `UIAutomation`). 

This PRD details the system specifications, fullstack architecture, queue management, and the specific RPA interaction flows for the core accounting modules.

---

## 2. System Architecture & Tech Stack
The project will follow a decoupled, distributed event-driven architecture to ensure GUI stability, scalability, and robust error handling.

### 2.1 Component Architecture Diagram
```
+--------------------------+
|  React + Vite Frontend   | <--- Visual Monitoring, Task Creation & Error Display
+--------------------------+
             |  HTTPS
             v
+--------------------------+
|  Bun API + Drizzle-ORM  | <--- Backend Controller & Task Scheduler
+--------------------------+
             |  PostgreSQL (Database: Persists tasks, logs, parents)
             |  Redis + BullMQ (Message Queue: Sequential dispatcher)
             v
+--------------------------+
|  Windows RPA Worker      | <--- Single-threaded Python Agent executing pywinauto
+--------------------------+
             |  GUI Commands (Focus, Clicks, Keystrokes)
             v
+--------------------------+
|  Express ERP Client      | <--- Win32 Desktop App
+--------------------------+
             |  Local LAN File Access
             v
+--------------------------+
| Express Shared Drive     | <--- Database Files (.DBF / FoxPro)
+--------------------------+
```

### 2.2 Tech Stack Selection Justification
*   **Frontend (React + Vite + TailwindCSS):** Modern, lightweight, and highly responsive single-page application framework for administrative dashboard monitoring. It allows real-time updates of tasks, errors, and failure screenshots.
*   **Backend (Bun + Drizzle-ORM + PostgreSQL):** Bun provides ultra-fast runtime performance and built-in SQLite/TypeScript support. Drizzle-ORM provides type-safe schema definitions and query builders. PostgreSQL provides resilient transaction storage, logging, and state hierarchy.
*   **Message Queue (Redis + BullMQ):** BullMQ on Redis acts as the central task distributor. Due to Windows GUI limitations, the RPA Worker must execute sequentially (`concurrency: 1`). BullMQ ensures tasks are processed in a FIFO (First-In-First-Out) manner without overlapping focus.
*   **RPA Worker (Python + Pywinauto):** Python provides rich libraries for error handling and system control. `Pywinauto` uses Windows Accessibility APIs to interact with Win32 controls without depending on exact screen coordinates.

---

## 3. Core Database Schema & Task Models
To handle document sequencing and conditional steps (e.g., cannot process payments before creating invoice bills), the database schema must support parent-child hierarchies and comprehensive state tracking.

### 3.1 Task Entity Definition (Drizzle-ORM Schema)
```typescript
import { pgTable, uuid, varchar, jsonb, pgEnum, timestamp, text } from 'drizzle-orm/pg-core';

export const taskStatusEnum = pgEnum('task_status', ['PENDING', 'PROCESSING', 'COMPLETED', 'FAILED']);
export const documentTypeEnum = pgEnum('document_type', ['RR', 'GR', 'PS', 'OE', 'IV', 'RE']);

export const tasks = pgTable('tasks', {
  id: uuid('id').primaryKey().defaultRandom(),
  documentType: documentTypeEnum('document_type').notNull(),
  payload: jsonb('payload').notNull(), // Stores the document header and details (e.g., date, supplier, items)
  status: taskStatusEnum('status').default('PENDING').notNull(),
  errorMessage: text('error_message'),
  screenshotUrl: text('screenshot_url'), // S3 or Local storage path for failure screenshots
  parentTaskId: uuid('parent_task_id').references(() => tasks.id), // For sequential workflows
  resultData: jsonb('result_data'), // Stores generated document numbers (e.g., invoice number) returned by RPA
  createdAt: timestamp('created_at').defaultNow().notNull(),
  updatedAt: timestamp('updated_at').defaultNow().notNull(),
});
```

### 3.2 Sequential Workflows (Dependency Management)
*   If a task has a `parentTaskId` specified, the scheduler must NOT push it to the active Redis queue until the parent task's status is `COMPLETED`.
*   Upon successful completion of a parent task, its `resultData` (e.g., the auto-generated `RR_number` or `IV_number` from Express ERP) must be merged into the child task's `payload` before execution.

---

## 4. Detailed Functional Specifications (Express ERP Business Rules & RPA Action Maps)

This section maps the actual business rules of Express ERP (extracted from training sources) directly to RPA execution logic.

### 4.1 Purchase Module (ระบบจัดซื้อและเจ้าหนี้)

#### 1. บันทึกซื้อเงินเชื่อ (Purchase Invoice - RR)
*   **Business Rules & Flow:**
    *   Initiated after receiving goods from a supplier to establish accounts payable and update inventory [1].
    *   RPA must navigate to **ซื้อ (Purchase) -> ข้อ 4 ซื้อเงินเชื่อ (Purchase Credit)** [1].
    *   Click **เพิ่ม (Add)** button [1].
    *   Skip **แผนก (Department)** by pressing `TAB` [1].
    *   Skip **เลขที่ใบรับสินค้า (Goods Received No.)** which begins with `RR` to let the system auto-generate the number [1].
    *   Input **วันที่ (Received Date)** [1].
    *   Select **ผู้จำหน่าย (Supplier)** (e.g., "ดิจิตอล จำกัด") [1].
    *   Link to **ใบสั่งซื้อ (PO)** by clicking the magnifying glass button and selecting the PO Number [1, 2].
    *   Input **เลขที่บิล (Invoice Number)** (e.g., "06/1225") and **ลงวันที่ (Invoice Date)** as shown on the supplier's tax invoice [2].
    *   Other fields like Credit Terms and Due Date are auto-calculated [2].
    *   In the white item grid, the system automatically pulls PO items [2].
    *   If receiving all PO items, RPA must click **เลือกทุกรายการ (Select All Items)** [2]. Otherwise, double-click items to modify actual quantities [3].
    *   Click **ทำงาน (Process)** button to populate items into the invoice [3].
    *   Click **บันทึก (Save)** [3].
    *   *System Integration:* The system automatically establishes the AP ledger, updates inventory stock, logs purchase VAT, and posts journal entries (Debit Inventory, Debit Purchase VAT, Credit AP) [4].
*   **RPA Error Handling:**
    *   If inventory valuation warnings or cost alerts popup, the RPA must detect the dialog and click "ตกลง" (OK) [3].
    *   RPA must check the AP Ledger report (Code 2D) [5] and Stock report (Code 5) [6, 7, 8] to verify posting.

#### 2. ใบลดหนี้/ส่งคืนสินค้า (Purchase Debit Note - GR)
*   **Business Rules & Flow:**
    *   Used for goods returned, damaged items, or pricing corrections [10].
    *   Navigate to **การเงิน (Finance) -> ข้อ 2 จ่ายเงิน (Payment) -> ข้อ 3 ใบลดหนี้ ส่งคืนสินค้า (Debit Note / Return)** [10].
    *   Click **เพิ่ม (Add)** [10]. Let the system auto-run the document number starting with `GR` [10].
    *   Input **วันที่ (Return Date)** and select **ผู้จำหน่าย (Supplier)** [10].
    *   Click magnifying glass to select and reference the original Purchase Invoice (RR Number) to net out [10].
    *   Input the original invoice's total value [10].
    *   Input **เลขที่ใบอนุมัติลดหนี้ (Supplier Debit Note ID)** (e.g., "07") and its date [11].
    *   Price type defaults to the referenced RR (typically exclusive of VAT) [11].
    *   In the item list, double-click the item being returned or discounted [11].
    *   *Crucial Logic:*
        *   If physically returning the item, select **ส่งคืนสินค้า (Return Goods) = Y** and enter the quantity and unit price [11].
        *   If it is a discount-only correction (no physical return), select **ส่งคืนสินค้า (Return Goods) = N**, input the quantity, and put the discount per unit in the amount field [11, 12].
    *   Click **ตกลง (OK)**, handle the FIFO cost warning popup by clicking OK [11, 12].
    *   Click **ทำงาน (Process)** [12]. The item list will show `return = y` or `return = n` [12].
    *   Under the payment settlement tab, the debit note type is defaulted to "เก็บไว้หักตอนจ่ายชำระหนี้" (Hold for settlement during payment) [13].
    *   Save the document [13].
    *   *System Integration:* Automatically updates the AP ledger (reduces outstanding AP), deducts inventory stock (if Return=Y), decreases purchase VAT (shown as negative VAT in reports), and posts reversed journal entries (Debit AP, Credit Inventory/Purchase Returns, Credit Purchase VAT) [14, 15, 16].

#### 3. จ่ายชำระหนี้ (Payment to Supplier - PS)
*   **Business Rules & Flow:**
    *   Triggered when payments are due to settle outstanding AP [17].
    *   Navigate to **การเงิน (Finance) -> ข้อ 2 จ่ายเงิน (Payment) -> ข้อ 4 จ่ายชำระหนี้ (Pay Supplier)** [17].
    *   Click **เพิ่ม (Add)**. Document starts with `PS` [17].
    *   Input payment date and select supplier [17].
    *   Click the white area under referenced invoices to pull unpaid documents [17].
    *   RPA must double-click and select both the **Purchase Invoice (RR)** and **Debit Note (GR)** to net them out [17].
    *   RPA can adjust the payment amount for partial payments [17, 18].
    *   Click **ทำงาน (Process)** [18]. Net payable is calculated [18].
    *   Input cash payment details in the cash field if paying by cash [18].
    *   If paying via other methods (e.g., prepaid cheque or bank transfer), enter details in the bottom "ชำระโดยอื่นๆ" (Pay by Others) section [18, 19].
    *   *Crucial Sequence Rule:* If paying a combination of Cash and Cheque, RPA must first input the Cash amount, click the **บันทึก (Save)** button once (system will warn that the payment does not equal the bill amount, click OK), and ONLY THEN double-click the bottom panel to select "เช็คจ่ายล่วงหน้า" (Prepaid Cheque), input the cheque number, bank, and amount [19].
    *   Click **บันทึก (Save)** to finalize [19, 20].
    *   *System Integration:* Verifies that "ยอดจ่ายจริง" (Actual Paid) matches "ยอดชำระ" (Total Bill). If they do not match, the system displays the warning **"ยอดเงินไม่เรียบร้อย"** and blocks posting [19, 20]. Posts journal entry (Debit Accounts Payable, Credit Cash, Credit Prepaid Cheque) [20, 21].

---

### 4.2 Expenses Module (ระบบบันทึกค่าใช้จ่ายอื่น ๆ)

#### 1. บันทึกค่าใช้จ่ายอื่น ๆ (Other Expense - OE)
*   **Business Rules & Flow:**
    *   Used for non-inventory expenses (e.g., water, electricity, advertising, fuel) [22].
    *   Expense codes must be pre-configured in **ซื้อ (Purchase) -> ข้อ 7 รายละเอียดค่าใช้จ่ายอื่น ๆ (Expense Details)** and mapped to appropriate GL accounts [22, 23].
    *   If paid immediately (cash/cheque), navigate to **ซื้อ (Purchase) -> ข้อ 5 บันทึกค่าใช้จ่ายอื่น ๆ (Other Expense)** [23, 24]. (If unpaid/deferred, use Purchase Credit - RR instead) [23].
    *   Click **เพิ่ม (Add)**. Document starts with `OE` [24].
    *   Select supplier (e.g., "Max Data") [24].
    *   Input Invoice Number, Invoice Date, and Description (max 30 characters) [24].
    *   In the details grid, click search (magnifying glass) to select the Expense Code (e.g., Advertising) and enter the amount [24, 25].
    *   Press Save. VAT is calculated automatically and Cash/Cheque details are updated [25].

#### 2. ภาษีหัก ณ ที่จ่าย (Withholding Tax - WHT)
*   **Business Rules & Flow:**
    *   Applicable when paying services/expenses that require withholding tax certificate generation [30].
    *   Within the OE window, click the **ภาษีหัก ณ ที่จ่าย (Withholding Tax)** button [30].
    *   In the popup, manually input **เล่มที่/เลขที่ (Book/No.)** (e.g., "08/001") [30].
    *   Verify certificate date, and ensure the supplier's Tax ID is populated [30].
    *   Specify the **ประเภทเงินได้ที่จ่าย (Income Category)** (e.g., "ค่าโฆษณา" - Advertising) [30].
    *   Input the taxable base amount (amount before VAT) and the **อัตราที่หัก (Tax Rate)** (e.g., 2%) [30].
    *   Select the correct tax filing category, typically **พ.ง.ด. 53** (P.N.D. 53 for corporations) [30, 31, 32].
    *   Supports up to two different tax rates/categories within one single withholding slip (using Group 1 and Group 2 fields) [31].
    *   Click **ตกลง (OK)** and **บันทึก (Save)** [31].
    *   *System Integration:* Generates tax certificate entries for monthly filing [31, 32].

---

### 4.3 Sales Module (ระบบงานขายและลูกหนี้)

#### 1. บันทึกขายเงินเชื่อ (Sales Invoice - IV)
*   **Business Rules & Flow:**
    *   Triggered when issuing a sales tax invoice to a customer with credit terms [33].
    *   Navigate to **ขาย (Sales) -> ข้อ 4 ขายเงินเชื่อ (Sales Credit)** [33].
    *   Click **เพิ่ม (Add)**. Document starts with `IV` [33].
    *   Select customer (e.g., "สบายใจ จำกัด") [33].
    *   If billing a branch office but establishing the main liability on the headquarter, use the **BU2 / Tool** field to specify the branch's tax address [33, 34].
    *   Input PO Reference, Salesman, and Sales Territory [34].
    *   Select items (e.g., Intel Pentium 3 750) and enter quantity and unit sales price [35].
    *   Click **บันทึก (Save)** [35].
    *   *System Integration:* Updates the AR ledger, immediately cuts inventory stock, posts Output VAT, and calculates COGS automatically under perpetual inventory rules (Debit AR, Credit Sales Revenue, Credit Output VAT, and Debit COGS, Credit Inventory) [36, 37, 38].

#### 2. ใบลดหนี้/รับคืนสินค้า (Customer Credit Note - SR)
*   **Business Rules & Flow:**
    *   Used for returned items or sales adjustments [39].
    *   Navigate to **การเงิน (Finance) -> ข้อ 1 รับเงิน (Receipt) -> ข้อ 4 ใบลดหนี้ รับคืนสินค้า (Credit Note / Return)** [39].
    *   Click **เพิ่ม (Add)**. Document starts with `SR` [39].
    *   Select customer and reference the original Sales Invoice (IV Number) [39].
    *   Double-click the item list, set **รับคืนสินค้า (Return Goods) = Y** if physically receiving the item back into the warehouse, and input quantity [40].
    *   Click **ทำงาน (Process)**. Column return will show `y` [40].
    *   Save document [40].
    *   *System Integration:* Reduces outstanding AR, returns goods to inventory, reverses output VAT (negative VAT in report), and posts reversed journal entries (Debit Sales Returns, Debit Output VAT, Credit AR, and Debit Inventory, Credit COGS) [41, 42].

#### 3. บันทึกรับชำระหนี้ (Receipt from Customer - RE)
*   **Business Rules & Flow:**
    *   Triggered when receiving payments from customers to settle AR [43].
    *   Navigate to **การเงิน (Finance) -> ข้อ 1 รับเงิน (Receipt) -> ข้อ 5 รับชำระหนี้ (Customer Payment)** [43].
    *   Click **เพิ่ม (Add)**. Document starts with `RE` [43].
    *   Select customer [43].
    *   Under referenced invoices, click the white grid [43].
    *   Select the **Sales Invoice (IV)**. Credit notes (SR) are automatically netted out if pre-configured [43, 44].
    *   Specify partial or full payment [44]. Click **ทำงาน (Process)** [44].
    *   *Payment Entry Rule:* Input Cash received. Before typing cheque details below, click **บันทึก (Save)**, dismiss the mismatch warning by clicking OK, then double-click the bottom "ชำระโดยอื่นๆ" (Pay by Others) panel to input Cheque details (Cheque No, Bank, Amount) [45].
    *   Press **บันทึก (Save)** to finalize [45, 46].
    *   *System Integration:* Validates that "ยอดชำระจริง" matches "ยอดชำระตามใบกำกับ" to clear the **"ยอดเงินไม่เรียบร้อย"** warning [45, 46]. Posts journal entries (Debit Cash, Debit Cash-basis Cheques, Credit AR) [46].

---

### 4.4 Service Module (ระบบงานบริการ - เกณฑ์เงินสด)

#### 1. ขายสินค้าบริการ (Service Sales - IV Service)
*   **Business Rules & Flow:**
    *   Unlike physical inventory, service sales VAT does not occur on the invoice date. It is realized on the receipt date (เกณฑ์เงินสด - Cash Basis) [48].
    *   Service items must be pre-configured under **สินค้า (Inventory) -> ข้อ 4 รายละเอียดสินค้าบริการ (Service Details)** (no stock tracking) [48].
    *   Navigate to Sales Credit (IV) and add service items [49].
    *   *Crucial Rule:* Upon pressing Save, the system will prompt to select the VAT rule. RPA must select **เกณฑ์เงินสด (Cash Basis)** [49, 50]. This can be verified on the payment settlement tab [50].
    *   *System Integration:* Posts deferred output VAT (Debit AR, Credit Service Revenue, Credit **ภาษีขายรอเลข - Deferred Output VAT**) [50]. It will NOT appear in the active sales tax report yet [50].

#### 2. บันทึกรับชำระหนี้ค่าบริการ (RE Service)
*   **Business Rules & Flow:**
    *   Triggered when receiving payment for service invoices [51].
    *   Navigate to Customer Payment (RE) and reference the Service IV [51].
    *   The system will show the service bill and the tax portion [51].
    *   Input payment details (Cash/Cheque) and save [51].
    *   RPA must click the **เครื่องพิมพ์สีแดง (Red Printer)** button to generate the **ใบเสร็จรับเงินทับใบกำกับภาษี (Receipt/Tax Invoice)** instead of the standard yellow printer [46, 52].
    *   *System Integration:* Automatically converts the deferred VAT into active VAT (Debit Cash, Credit AR, and Debit **ภาษีขายรอเลข - Deferred Output VAT**, Credit **ภาษีขาย - Output VAT**) [52]. The transaction now appears in the monthly sales tax report [52].

---

## 5. Non-Functional Requirements & Security Guidelines

### 5.1 Window Focus and GUI Stability
*   The RPA Worker must have absolute window focus during keystroke emulation (`pywinauto.send_keys`).
*   To prevent focus hijacking, the Windows OS session running the RPA Worker must be dedicated solely to the robot. External user interactions are strictly prohibited on that specific machine or active session.

### 5.2 Autologon and Active Session Persistence
*   If running on a headless VM, the Windows session must be configured with Windows Autologon.
*   Disconnecting from RDP must not terminate the GUI session. Use a session loop script (`tscon.exe`) to redirect the remote desktop connection back to the active console local session.

### 5.3 Error Recovery & Auto-Healing (State Reset)
*   Every task must have a maximum execution timeout (e.g., 90 seconds).
*   If a task hangs, the Python worker must capture a screenshot, save it to `/workspace/scratch/error_screenshot.png`, kill the Express ERP process via `taskkill /F /IM Express.exe`, restart the program, re-authenticate, and log the failure status back to the Bun API.

---

## 6. Task Execution Sequence

```
[Bun API (BullMQ)] ---> (Enqueue Task ID) ---> [Redis]
                                                 |
                                                 v
[Python Worker] <--- (Poll Queue: Concurrency=1) --+
      |
      +---> 1. Bring Express ERP to focus
      +---> 2. Scan for open dialogs / Clear state (ESC)
      +---> 3. Match document type (RR, GR, PS, OE, IV, RE)
      +---> 4. Emulate GUI entry using mapped elements
      +---> 5. Handle cost/FIFO/payment validation popups
      +---> 6. Capture Auto-Run Document ID from screen
      +---> 7. Click Save
      |
      +---> [SUCCESS] ---> Call Bun API (PATCH /api/tasks/:id) with status=COMPLETED & doc_id
      |
      +---> [FAILURE] ---> Capture screen -> taskkill -> Call Bun API with status=FAILED & error log
```

---

## 7. Implementation Roadmap
*   **Milestone 1:** Use **Accessibility Insights** to map elements on all six target document windows.
*   **Milestone 2:** Build standalone local Python RPA scripts for each document type, implementing strict error validation.
*   **Milestone 3:** Deploy Bun API with PostgreSQL schema and Redis + BullMQ scheduler (`concurrency = 1`).
*   **Milestone 4:** Build the React + Vite frontend dashboard to monitor queues and view failure screenshots.
*   **Milestone 5:** Deploy the Windows RPA Worker on a dedicated on-premise Windows VM and perform end-to-end integration testing.
